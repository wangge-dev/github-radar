'use strict';

const $ = selector => document.querySelector(selector);
const views = {top:'综合推荐', fresh:'今日新增', weekly:'本周精选', shortlist:'待测清单', niche:'潜力新星', wakeup:'近期更新', peer:'资讯提及', all:'全部', ignored:'已忽略'};
const tiers = {A:'开箱即用', B:'Skill / 桌面端', C:'Python / 脚本', D:'Docker 部署', E:'高配 / 源码'};
const states = {new:'未决定', shortlist:'待测中', testing:'实测中', published:'已发布', watching:'观察中', seen:'已阅', ignored:'已忽略'};
const icons = {
  wakeup:'M3 12a9 9 0 1 0 2-6L3 9m0-5v5h5m4-2v5l3 2',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  refresh:'M3 11a9 9 0 0 1 16-5l2 3m0-6v6h-6M21 13a9 9 0 0 1-16 5l-2-3m0 6v-6h6',
  down:'M6 9l6 6 6-6', prev:'M15 6l-6 6 6 6', next:'M9 6l6 6-6 6', x:'M5 5l14 14M19 5 5 19',
  link:'M10 13a5 5 0 0 0 7 .1l4-4A5 5 0 0 0 14 2l-2 2M14 11a5 5 0 0 0-7-.1l-4 4A5 5 0 0 0 10 22l2-2',
  settings:'M3 7h4m6 0h8M3 17h9m6 0h3M7 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0M12 17a3 3 0 1 0 6 0 3 3 0 1 0-6 0',
  folder:'M2 5a2 2 0 0 1 2-2h5l3 4h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM2 10h20',
  search:'M17 17l5 5M2 10a8 8 0 1 0 16 0 8 8 0 1 0-16 0',
  reset:'M3 3v6h6M3 9a9 9 0 1 1 0 6', doc:'M5 2h9l5 5v15H5zM14 2v6h5M9 12h6m-6 5h6',
  shortlist:'M6 3h12v18l-6-5-6 5z', top:'M3 18l7-7 4 4 7-9m-7 0h7v7',
  niche:'M2 9l5-6h10l5 6-10 12zM2 9h20M8 9l4 12 4-12-4-6z',
  peer:'M15 11a4 4 0 1 0 0-8m2 11q5 0 5 7M1 21c0-9 14-9 14 0M4 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0',
  all:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  copy:'M9 9h12v12H9zM5 15H3V3h12v2', external:'M11 5H4v15h15v-7M14 3h7v7m0-7L10 14'
};
const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[key]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(el => el.insertAdjacentHTML('afterbegin', icon(el.dataset.icon)));

const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[ch]);
const show = value => esc(value || '—');
const exact = n => n == null ? '—' : n.toLocaleString('zh-CN');
function num(n, signed=false) {
  if (n == null) return '—';
  const a = Math.abs(n);
  const text = a >= 1e8 ? (n/1e8).toFixed(2)+' 亿' : a >= 1e4 ? (n/1e4).toFixed(2)+' 万' : exact(n);
  return `<span title="${esc(exact(n))}">${signed && n>0 ? '+' : ''}${esc(text)}</span>`;
}

async function api(path, data) {
  const response = await fetch('/api/'+path, data === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok || result.error) throw new Error(result.error || '请求未完成，请稍后重试');
  return result;
}

function report(err) {
  const box = $('dialog[open] .error');
  if (box) box.textContent = err.message;
  else {
    $('#progress').hidden = false;
    $('#progress').textContent = err.message;
  }
}
function handle(fn) {
  return async event => {
    try { await fn(event); } catch (err) { report(err); }
  };
}
async function busy(button, label, task) {
  const original = button.innerHTML;
  button.disabled = true;
  button.textContent = label;
  try { await task(); }
  finally {
    button.disabled = false;
    button.innerHTML = original;
  }
}

let overview, view='top', offset=0, request=0;
const limit=30;
const filters=['category','deploy_tier','status','q','sort'];
for (const [key,label] of Object.entries(tiers)) $('#deploy_tier').add(new Option(label,key));
for (const [key,label] of Object.entries(states)) {
  $('#decision select').add(new Option(label,key));
  $('#status').add(new Option(label,key));
}

function renderOverview(data) {
  overview = data;
  const library=data.local_library_enabled;
  if (!library && view==='peer') view='top';
  $('[data-mode="peers-only"]').hidden=!library;
  const cards = {shortlist:'待测清单', top:'综合推荐（≥65 分）', niche:'潜力新星',
    ...(library?{peer:'近期资讯提及'}:{wakeup:'本周版本更新'}), all:'仓库总档案'};
  // A running V2 process can serve the new static files before it has restarted.
  const legacy = !('fresh' in data.stats);
  for (const option of document.querySelectorAll('option[value="first_seen"],option[value="seen"]')) option.hidden=legacy;
  $('#views').innerHTML=Object.entries(views).filter(([key])=>key in data.stats).map(([key,label])=>
    `<button data-view="${key}">${label}<span>${exact(data.stats[key])}</span></button>`).join('');
  const run = data.last_scan;
  const stamp = run?.finished_at?.slice(0,16).replace('T',' ');
  $('#meta').textContent = stamp ? `数据更新 ${stamp}　·　GitHub 剩余请求次数 ${exact(run.rate_limit_remaining)}` : '扫描 GitHub 或贴入仓库链接，挑选值得试用的工具。';
  if (stamp && run.summary_text) $('#meta').append(document.createElement('br'),run.summary_text);
  if (legacy) $('#meta').append(document.createElement('br'),'请重启雷达服务，再刷新页面使用「今日新增」和「已阅」。');
  const warnStamp = (run?.finished_at || run?.started_at || '').slice(0,16).replace('T',' ');
  $('#warning').hidden = !run?.error_text;
  $('#warning summary').textContent = warnStamp ? `上次扫描有未完成项（${warnStamp}），查看原因` : '上次扫描有未完成项，查看原因';
  $('#warning pre').textContent = run?.error_text || '';
  $('#kpis').innerHTML = Object.entries(cards).map(([key,label])=>
    `<button data-view="${key}"><span class="line">${label} ${icon(key)}</span><strong>${num(data.stats[key])}</strong></button>`
  ).join('');
}

function tags(r) {
  return (r.tracks||[]).map(t=>`<span class="badge">${esc(t)}</span>`).join('');
}
function todayBadge(r) {
  return r.first_seen_at?.slice(0,10)===overview.today ? '<span class="badge hot today">今日新</span>' : '';
}
function quick(r) {
  if (r.owner_blocked || r.is_blocked) return `<span class="badge">${r.owner_blocked?'作者已屏蔽':'已拦截'}</span>`;
  if (['shortlist','testing','published'].includes(r.status)) return `<span class="badge hot">${states[r.status]}</span>`;
  const add = '<button class="text" data-set="shortlist">加入待测</button>';
  if (r.status==='ignored' || !('fresh' in overview.stats)) return add;
  return add + (r.status==='seen' ? '<span class="badge">已阅</span>' : '<button class="text" data-set="seen">已阅</button>');
}
function row(r) {
  const name = esc(r.full_name);
  const use = show(r.one_liner_zh || r.description);
  const source = show(r.source_summary);
  const score = r.stars_total==null && !r.description ? null : r.score_total;
  const action = r.status==='ignored' ? 'new' : 'ignored';

  return `<tr data-name="${name}">
    <td><div class="repoTitle"><button class="cut name" title="${name}">${show(r.display_name || r.full_name)}</button>${todayBadge(r)}</div>
        <small class="cut purpose" title="${use}">${use}</small></td>
    <td class="num"><strong>${num(score)}</strong>${score==null?'':`<progress value="${Number(score)}" max="100"></progress>`}</td>
    <td><span class="category">${show(r.primary_category)}</span><small>${tags(r)}</small></td>
    <td class="num"><strong>${num(r.stars_total)}</strong>${r.stars_1d>0?`<small class="growth">${num(r.stars_1d,true)} 今日</small>`:''}</td>
    <td title="${show(r.deploy_reason)}">${show(r.deploy_label)}</td>
    <td><span class="cut peer" title="${source}">${source}</span></td>
    <td><div class="quick">${quick(r)}
        ${r.is_blocked||r.owner_blocked||r.status==='published'?'':`<button class="text" data-set="${action}">${action==='new'?'恢复':'忽略'}</button>`}</div></td>
  </tr>`;
}

function pick(r,i) {
  return `<section class="pick" data-name="${esc(r.full_name)}">
    <div class="rank">${String(i+1).padStart(2,'0')}</div>
    <div class="pickBody">
      <div class="pickTitle"><button class="name">${show(r.display_name)}</button>${todayBadge(r)}
        <a target="_blank" rel="noopener noreferrer" href="https://github.com/${esc(r.display_name || r.full_name)}" aria-label="在 GitHub 打开 ${esc(r.full_name)}" title="打开 GitHub">${icon('external')}</a>
      </div>
      <p class="purpose">${show(r.one_liner_zh)}</p>
      <div class="why">${r.reasons.map(line=>`<div title="${esc(line)}">${esc(line)}</div>`).join('')||'评分依据待补充'}</div>
    </div>
    <div class="metrics num"><strong>${num(r.score_total)}</strong> 分
      <div>Star ${num(r.stars_total)}</div>
      <span title="${show(r.deploy_reason)}">${show(r.deploy_label)}</span>
      <div>${quick(r)}</div>
    </div>
  </section>`;
}
$('#copyWeek').onclick=handle(async event=>{
  const b=event.currentTarget;
  const response=await fetch('/api/export/weekly');
  if (!response.ok) throw new Error('周报读取失败，请重试');
  await navigator.clipboard.writeText(await response.text());
  await busy(b,'已复制',()=>new Promise(done=>setTimeout(done,1300)));
});
async function list() {
  const id = ++request;
  const markPage = $('#markPage');
  markPage.hidden = true;
  for (const b of document.querySelectorAll('nav button')) b.setAttribute('aria-pressed', b.dataset.view===view);
  const weekly=view==='weekly';
  $('#weekly').hidden=!weekly;
  $('#listing').hidden=$('.controls').hidden=weekly;
  if (weekly) {
    const data=await api('export/weekly?format=json');
    if (id!==request) return;
    $('#logic').textContent=data.logic;
    $('#picks').innerHTML=data.items.map(pick).join('') ||
      '<p class="muted">近 7 天暂无符合条件的项目。可先扫描，再回来查看。</p>';
    return;
  }
  const query = new URLSearchParams({view, limit, offset});
  const labels = [views[view]];
  for (const key of filters) {
    const el = $('#'+key);
    if (el.value.trim()) {
      query.set(key,el.value.trim());
      labels.push(el.selectedOptions?.[0]?.text || '“'+el.value.trim()+'”');
    }
  }
  $('#range').textContent = labels.join('　/　');
  const {items,total} = await api('repos?'+query);
  if (id!==request) return;
  if (offset && offset>=total) { offset=Math.max(0,offset-limit); return list(); }
  $('#repos tbody').innerHTML = items.map(row).join('');
  const names = items.filter(r=>r.status==='new').map(r=>r.full_name);
  markPage.hidden = !('fresh' in overview.stats) || !names.length || !['top','fresh','niche','peer'].includes(view);
  markPage.onclick = handle(()=>busy(markPage,'保存中…',async()=>{
    await api('decide-batch',{names,status:'seen'});
    await refresh();
  }));
  $('.scroll').scrollTop = 0;
  $('#empty').hidden = !!items.length;
  $('#empty').innerHTML = overview?.stats.all
    ? '没有符合条件的仓库 <button data-view="all" data-clear>查看全部</button>'
    : '还没有仓库，先扫描或贴链接体检。<button data-mode="quick">快速扫描</button>';
  $('#prev').disabled = !offset;
  $('#next').disabled = offset+items.length>=total;
  $('#count').textContent = total ? `${exact(offset+1)}–${exact(offset+items.length)} / ${exact(total)} 条` : '共 0 条';
}
async function refresh() {
  renderOverview(await api('overview'));
  await list();
}
function filter(nextView=view,reset=false) {
  if (reset) for (const key of filters) $('#'+key).value = key==='sort'?'score':'';
  view=nextView;
  offset=0;
  list().catch(report);
}
$('#prev').onclick=handle(()=>{offset-=limit; return list();});
$('#next').onclick=handle(()=>{offset+=limit; return list();});
$('#reset').onclick=()=>filter(view,true);
let typing;
for (const key of filters) $('#'+key).oninput=()=>{
  clearTimeout(typing);
  if (key==='status' && $('#status').value) view='all';
  typing=setTimeout(()=>filter(),key==='q'?220:0);
};

let pollTimer;
function scanning(active,message) {
  $('#scan').disabled = $('#modes').disabled = active;
  $('#progress').hidden = !active;
  $('#progress').textContent = message || '扫描中…';
}
async function poll() {
  clearTimeout(pollTimer);
  const busy = $('#scan').disabled;
  try {
    const status = await api('scan/status');
    scanning(status.running,status.message);
    if (busy && !status.running) {
      await refresh();
      if (status.message && status.message!==overview.last_scan?.summary_text) {
        $('#progress').textContent = status.message;
        $('#progress').hidden = false;
      }
    }
    if (status.running) pollTimer=setTimeout(poll,1500);
  } catch(err) {
    scanning(false);
    report(err);
  }
}
async function scan(mode) {
  if ($('#scan').disabled) return;
  scanning(true);
  try { await api('scan',{mode}); }
  catch(err) { scanning(false); throw err; }
  await poll();
}
$('#scan').onclick=handle(async ()=>{
  const cfg = await api('config').catch(()=>({}));
  return scan(cfg.github_token ? 'full' : 'quick');
});
$('#modes').onclick=()=>{
  const pos = $('.scan').getBoundingClientRect();
  $('#choices').style.left=pos.x+'px';
  $('#choices').style.top=pos.bottom+4+'px';
};
$('#picks').onclick=$('#repos tbody').onclick=handle(async event=>{
  if(event.target.closest('a')) return;
  const item=event.target.closest('[data-name]');
  if (!item) return;
  const name=item.dataset.name;
  const button=event.target.closest('[data-set]');
  if (!button) return detail(name);
  await busy(button,'保存中…',async ()=>{
    await api('decide',{name,status:button.dataset.set});
    await refresh();
  });
});

function copyButton(value,label='复制') {
  return `<button type="button" data-copy="${esc(value)}">${icon('copy')} ${label}</button>`;
}
function trend(snapshots) {
  const points = snapshots.filter(s=>s.stars_total!=null).slice(-30);
  if (!points.length) return '—';
  const values = points.map(s=>s.stars_total);
  const lo = Math.min(...values), hi=Math.max(...values);
  const days = points.map(p=>Date.parse(p.snap_date));
  const xy = values.map((v,i)=>[
    points.length===1 ? 300 : 8+584*(days[i]-days[0])/(days.at(-1)-days[0]),
    hi===lo ? 48 : 88-80*(v-lo)/(hi-lo)
  ]);
  return `<svg id="chart" viewBox="0 0 600 96" preserveAspectRatio="none" role="img" aria-label="最近 ${values.length} 次 Star 记录">
      <polyline vector-effect="non-scaling-stroke" stroke-width="2" points="${xy.join(' ')}"/>
      ${xy.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4" fill="currentColor"><title>${show(points[i].snap_date)} · ${exact(values[i])}</title></circle>`).join('')}
    </svg><div class="line muted"><span>${show(points[0].snap_date)} · ${num(values[0])}</span><span>${show(points.at(-1).snap_date)} · ${num(values.at(-1))}</span></div>`;
}
function evidence(r) {
  const command=`请调用 python -X utf8 cli.py detail ${r.full_name} --json 核对这个仓库，并给我出一份真机实测方案。`;
  const facts = {
    '输入 → 输出':r.input_output, '适用人群':r.target_audience,
    '部署与系统':[r.deploy_label,r.deploy_reason].filter(Boolean).join(' · '),
    '许可证':r.license_spdx, '使用边界':r.caveats, '脱敏测试素材':r.test_material_hint
  };
  return `<div class="actions">
    <a href="https://github.com/${esc(r.display_name || r.full_name)}" rel="noopener noreferrer" target="_blank">GitHub ${icon('external')}</a>
    ${copyButton(r.full_name,'复制仓库名')} ${copyButton(command,'复制 AI 实测指令')}</div>
    ${tags(r)}
    <p>${show(r.one_liner_zh)}</p>
    ${r.description && !r.description.startsWith((r.one_liner_zh||'').slice(0,40)) ? `<p class="muted">${show(r.description)}</p>` : ''}
    <h3>九维评分 · ${r.stars_total==null && !r.description?'待补资料':num(r.score_total)+' / 100'}</h3>
    ${r.penalty_reason ? `<p class="error">${show(r.penalty_reason)}</p>` : ''}
    <table><thead><tr><th>维度</th><th class="num">得分</th><th>判分依据</th></tr></thead>
    <tbody>${(r.breakdown||[]).map(dim=>`<tr><td>${show(dim.label)}</td><td class="num">${num(dim.score)} / ${num(dim.max)}</td><td>${show(dim.reason)}</td></tr>`).join('') || '<tr><td colspan="3">暂无评分依据</td></tr>'}</tbody></table>
    <h3>上手前核对</h3>
    <dl>${Object.entries(facts).map(([k,v])=>`<dt>${k}</dt><dd>${show(v)}</dd>`).join('')}</dl>
    <h3>Star 走势与最新版本</h3>
    <p>累计 ${num(r.stars_total)}　日增 ${num(r.stars_1d,true)}　周增 ${num(r.stars_7d,true)}</p>
    ${trend(r.snapshots||[])}
    <p>最新发布　${show(r.latest_release_tag)} · ${show(r.latest_release_at?.slice(0,10))}</p>
    <pre>${show(r.latest_release_notes)}</pre>
    <h3>来源与动态</h3><p>${show(r.source_summary)}</p>
    ${(r.mentions||[]).map(m=>`<article>
      <div>${m.is_own_account?'<span class="badge hot">已写</span>':''}${show(m.account)} · ${show(m.article_date)}</div>
      <b>${show(m.article_title)}</b>
      <div class="line"><small>${show(m.local_md_path)}</small>${m.local_md_path?copyButton(m.local_md_path,'复制路径'):''}</div>
    </article>`).join('')}
    <details><summary>核对 README 首屏</summary><pre>${show(r.readme_excerpt)}</pre></details>`;
}

let current;
function openDialog(id) {
  const box=$(id);
  box.querySelector('.error').textContent='';
  box.showModal();
  box.scrollTop=0;
}
async function detail(name) {
  const r = await api('repo?'+new URLSearchParams({name}));
  if ($('dialog[open]')) return;
  current=r;
  $('#repoTitle').textContent=r.display_name||r.full_name;
  $('#evidence').innerHTML=evidence(r);
  $('#decision select').value=r.status;
  $('#publish').hidden=r.status==='published' || r.is_blocked || r.owner_blocked;
  $('#decision textarea').value=r.user_note||'';
  $('#block').textContent=isBlocked(r.owner)?'解除作者屏蔽':'屏蔽此作者';
  openDialog('#drawer');
  $('#evidence').scrollTop=0;
}
function isBlocked(owner) {
  return overview.blocked_owners?.some(b=>b.owner_lower===owner.toLowerCase());
}
async function toggleBlock(owner) {
  const blocked=isBlocked(owner);
  if (!blocked && !confirm('屏蔽 '+owner+' 的所有仓库？可在设置中解除。')) return;
  await api(blocked?'unblock-owner':'block-owner',{owner,reason:'手动设置'});
  await refresh();
  if ($('#drawer').open) $('#drawer').close();
  else renderBlocks();
}
$('#block').onclick=handle(()=>toggleBlock(current.owner));
$('#publish').onclick=()=>{ $('#decision select').value='published'; $('#decision').requestSubmit(); };
$('#decision').onsubmit=handle(event=>{
  event.preventDefault();
  const data=Object.fromEntries(new FormData(event.target));
  return busy($('#decision .primary'),'保存中…',async()=>{
    await api('decide',{name:current.full_name,...data});
    $('#drawer').close();
    await refresh();
  });
});
$('#add').onclick=()=>openDialog('#paste');
$('#addForm').onsubmit=handle(event=>{
  event.preventDefault();
  const url=$('#addForm input').value.trim();
  $('#addForm .error').textContent='';
  return busy($('#addForm .primary'),'正在读取 GitHub…',async()=>{
    const r = await api('add',{url});
    const active=$('#paste').open;
    if (active) {
      $('#paste').close();
      $('#addForm').reset();
    }
    await refresh();
    if (active) await detail(r.full_name);
  });
});
function renderBlocks() {
  const rows=(overview.blocked_owners||[]).map(b=>`<div class="line"><span>${show(b.owner_lower)} · ${show(b.reason)}</span><button type="button" data-unblock="${esc(b.owner_lower)}">解除屏蔽</button></div>`);
  $('#blocks').innerHTML=rows.length?'<b>已屏蔽作者</b>'+rows.join(''):'';
}
const fields=$('#configForm').elements;
let presets, appliedPreset;
const splitList=value=>value.split(/[,，\n]/).map(s=>s.trim()).filter(Boolean);
function categories(groups) {
  $('#category').replaceChildren(new Option('全部赛道',''));
  for (const key of [...Object.keys(groups),'未分类']) $('#category').add(new Option(key,key));
}
function addGroup(name='',group={priority:'S',keywords:[]}) {
  const el=document.createElement('div');
  el.className='group';
  el.innerHTML=`<div class="line"><input aria-label="赛道名" placeholder="赛道名" value="${esc(name)}">
    <select aria-label="优先级">${['S','A','B','C'].map(k=>`<option>${k}</option>`).join('')}</select>
    <button type="button" class="text">移除</button></div>
    <textarea rows="2" aria-label="关键词" placeholder="关键词，用逗号分隔">${esc(group.keywords.join(', '))}</textarea>`;
  el.querySelector('select').value=group.priority;
  el.querySelector('button').onclick=()=>el.remove();
  $('#groups').append(el);
}
function loadGroups(cfg) {
  $('#groups').replaceChildren();
  for(const [name,group] of Object.entries(cfg.keyword_groups)) addGroup(name,group);
  fields.watch_owners.value=cfg.watch_owners.join(', ');
}
function describe() {
  $('#description').textContent=presets[fields.preset.value].description;
}
$('#newGroup').onclick=()=>addGroup();
fields.preset.onchange=()=>{describe(); $('#description').textContent+=' 点「加载模板」后替换下方内容。';};
$('#applyPreset').onclick=()=>{
  appliedPreset=fields.preset.value;
  loadGroups(presets[appliedPreset]);
  $('#description').textContent='已载入关键词和关注作者，保存后生效。';
  $('#keywords').open=true;
};
function library() {
  $('#paths').hidden=!fields.local_library_enabled.checked;
  $('#libState').textContent=fields.local_library_enabled.checked?'已开启':'已关闭';
}
fields.local_library_enabled.onchange=library;
async function pending() {
  const {items}=await api('repos?view=shortlist&limit=200');
  $('#pending').innerHTML=items.map(r=>`<div class="line"><span>${show(r.display_name)}</span><button type="button" data-publish="${esc(r.full_name)}">标记已发布</button></div>`).join('');
}
$('#publishSettings').ontoggle=handle(async event=>{
  if (event.target.open) await pending();
});
$('#publishSettings').onclick=handle(async event=>{
  const b=event.target.closest('button');
  if (!b) return;
  const name=b.dataset.publish || $('#publishedName').value.trim();
  if (!name) throw new Error('请填写仓库名');
  await busy(b,'保存中…',async()=>{
    await api('decide',{name,status:'published'});
    $('#publishedName').value='';
    $('#description').textContent=name+' 已标记为已发布';
    $('#configForm .error').textContent='';
    await refresh();
    await pending();
  });
});
async function settings(exportsOnly) {
  const cfg=await api('config');
  presets=cfg.presets;
  appliedPreset=cfg.preset;
  $('#configForm').hidden=exportsOnly;
  $('#exports').hidden=!exportsOnly;
  $('#settingsTitle').textContent=exportsOnly?'AI 导出目录':'设置与令牌';
  for (const el of document.querySelectorAll('#settings details')) el.open=false;
  fields.preset.replaceChildren(...Object.entries(presets).map(([key,t])=>new Option(t.name,key)));
  for (const key of ['preset','port','own_account','wechat_library_db','wechat_library_articles_dir']) fields[key].value=cfg[key];
  fields.peer_accounts.value=cfg.peer_accounts.join(', ');
  fields.local_library_enabled.checked=cfg.local_library_enabled;
  $('#publishedName').value='';
  describe();
  library();
  loadGroups(cfg);
  fields.github_token.value='';
  fields.github_token.placeholder=cfg.github_token?'已配置':'未配置，可留空';
  renderBlocks();
  $('#exports').innerHTML=`<h3>本地路径与命令</h3>
    ${[overview.exports_dir,'python -X utf8 cli.py fresh --limit 10 --json','python -X utf8 cli.py top --limit 10 --json','python -X utf8 cli.py shortlist --json','python -X utf8 cli.py weekly --json']
      .map(value=>`<div class="line"><code>${show(value)}</code>${copyButton(value)}</div>`).join('')}
`;
  openDialog('#settings');
}
$('#setup').onclick=handle(()=>settings(false));
$('#folder').onclick=handle(()=>settings(true));
$('#settings').onclose=()=>{$('#configForm [name=github_token]').value='';};
$('#configForm').onsubmit=handle(event=>{
  event.preventDefault();
  const data=Object.fromEntries(new FormData(event.target));
  data.port=Number(data.port);
  data.preset=appliedPreset;
  data.local_library_enabled=fields.local_library_enabled.checked;
  data.keyword_groups=Object.create(null);
  for (const el of document.querySelectorAll('.group')) {
    const name=el.querySelector('input').value.trim();
    const keywords=splitList(el.querySelector('textarea').value);
    if (!name || name in data.keyword_groups || !keywords.length) throw new Error('请检查赛道名是否重复，赛道和关键词均不能为空');
    data.keyword_groups[name]={priority:el.querySelector('select').value,keywords};
  }
  for (const key of ['watch_owners','peer_accounts']) data[key]=splitList(data[key]);
  return busy($('#configForm .primary'),'保存中…',async()=>{
    const saved=await api('config',data);
    categories(saved.keyword_groups);
    offset=0;
    $('#settings').close();
    await refresh();
  });
});

document.addEventListener('click',handle(async event=>{
  const b=event.target.closest('button');
  if (!b) return;
  const d=b.dataset;
  if (b.classList.contains('close')) b.closest('dialog').close();
  if (d.view) filter(d.view,true);
  if (d.mode) {
    $('#choices').hidePopover();
    await scan(d.mode);
  }
  if (d.copy) {
    await navigator.clipboard.writeText(d.copy);
    await busy(b,'已复制',()=>new Promise(done=>setTimeout(done,1100)));
  }
  if (d.unblock) await toggleBlock(d.unblock);
}));

async function start() {
  const cfg=await api('config');
  categories(cfg.keyword_groups);
  if (location.hash==='#weekly') view='weekly';
  await refresh();
  await poll();
}
start().catch(report);

