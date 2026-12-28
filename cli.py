"""Command line front-end for human review and structured AI retrieval."""
import argparse
import sys

import config
import db
import exporter
from radar import Radar
import queries


def parser():
    p = argparse.ArgumentParser(description='开源仓库监测雷达')
    sub = p.add_subparsers(dest='action',required=True)
    scan = sub.add_parser('scan')
    scan.add_argument('--mode',choices=db.MODES,default='quick')
    scan.add_argument('--limit-enrich',type=int,default=20)
    for cmd in ('top','fresh','weekly','shortlist','search','detail'):
        s = sub.add_parser(cmd)
        s.add_argument('--json',action='store_true')
        if cmd in ('top','fresh'):
            s.add_argument('--limit',type=int,default=10)
        if cmd=='top':
            s.add_argument('--track',default='')
            s.add_argument('--category',default='')
            s.add_argument('--min-score',type=int,default=0)
            s.add_argument('--status',choices=db.STATUSES,default='')
        elif cmd in ('detail','search'):
            s.add_argument('query')
    sub.add_parser('add').add_argument('url')
    dec = sub.add_parser('decide')
    dec.add_argument('name')
    dec.add_argument('status',choices=db.STATUSES)
    dec.add_argument('--note')
    for cmd in ('block-owner','unblock-owner'):
        s = sub.add_parser(cmd)
        s.add_argument('owner')
        if cmd=='block-owner':
            s.add_argument('--reason',default='')
    sub.add_parser('export')
    sub.add_parser('sync-published')
    return p


def main(argv=None,root=config.ROOT):
    args = parser().parse_args(argv)
    r = Radar(root)
    action = args.action
    if action=='scan':
        run = r.scan(args.mode,args.limit_enrich)
        print(config.dumps(run))
        return int(run['status']=='failed')
    if action=='export':
        print(exporter.export(root))
    elif action=='sync-published':
        print(f'标为已发布 {r.sync_published():,} 个仓库')
    elif action=='add':
        print(config.dumps(r.add(args.url)))
    elif action=='decide':
        print(config.dumps(r.decide(args.name,args.status,args.note)))
    elif action in ('block-owner','unblock-owner'):
        print(config.dumps(r.block(args.owner,getattr(args,'reason',''),action=='unblock-owner')))
    elif action=='detail':
        result = r.read(queries.detail,args.query)
        for field in ('signals','score_breakdown_json','tracks_json'):
            result.pop(field,None)
        print(config.dumps(result))
    else:
        if action=='top':
            result = r.read(queries.select,'all' if args.status else 'ranked',limit=args.limit,
                            track=args.track,category=args.category,min_score=args.min_score,status=args.status)
        elif action=='fresh':
            result = r.read(queries.select,'fresh',limit=args.limit)
        elif action=='weekly':
            result = r.read(queries.weekly)
        elif action=='shortlist':
            result = r.read(queries.select,'shortlist',limit=-1,export=True)
        else:
            result = r.read(queries.select,'all',q=args.query,limit=-1)
        if args.json:
            print(config.dumps(result['items']))
        else:
            for row in result['items']:
                print(f"{row['score_total']:3}  {row['display_name']}  {row['deploy_label']}  {row['one_liner_zh']}  {row['source_summary']}  {row['user_note']}")
            if not result['items']:
                print('没有符合条件的仓库。')
    return 0


if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if stream:
            stream.reconfigure(encoding='utf-8')
    try:
        sys.exit(main())
    except (ValueError,KeyError,OSError,db.sqlite3.Error) as err:
        sys.exit(str(err))
