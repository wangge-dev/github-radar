"""Loopback-only HTTP service. No dependency on a framework or working directory."""
import argparse
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser

import config
import db
import exporter
from radar import Radar
import queries

HOST = '127.0.0.1'
APP = 'OpenSourceRadar'
STATIC = {'/':'index.html','/static/styles.css':'styles.css',
          '/static/tokens.css':'tokens.css','/static/app.js':'app.js'}


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self,radar,port):
        self.radar = radar
        self.guard = threading.Lock()
        self.progress = dict(running=False,message='')
        super().__init__((HOST,port),Handler)

    def scan(self,mode,limit):
        if mode not in db.MODES or type(limit) is not int or limit<0:
            raise ValueError('扫描参数无效')

        def report(message):
            self.progress = dict(running=True,message=message)

        def worker():
            try:
                result = self.radar.scan(mode,limit,report)
                msg = result['summary_text'] if result['status']!='failed' else result['error_text']
            except ValueError as err:
                msg = str(err)
            except Exception:
                msg = '扫描未完成，请检查数据库和导出目录'
            with self.guard:
                self.progress = dict(running=False,message=msg)
        with self.guard:
            if self.progress['running']:
                raise ValueError('扫描正在进行')
            report('准备扫描')
            threading.Thread(target=worker,daemon=False).start()
            return self.progress


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self,*args):
        pass

    def send(self,value,code=200,mime='application/json'):
        data = value if isinstance(value,bytes) else config.dumps(value).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        path = urlsplit(self.path)
        r = self.server.radar
        host = self.headers.get('Host','')
        port = self.server.server_port
        if host not in (f'{HOST}:{port}',f'localhost:{port}') or self.headers.get('Origin','http://'+host)!='http://'+host:
            return self.send({'error':'只允许本机同源请求'},403)
        if self.command=='POST':
            length = int(self.headers.get('Content-Length','0'))
            if not 0<length<=65536 or self.headers.get_content_type()!='application/json':
                raise ValueError('请提交有效的 JSON 对象')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body,dict):
                raise ValueError('请提交 JSON 对象')
            if path.path=='/api/scan':
                return self.send(self.server.scan(body.get('mode','quick'),body.get('limit_enrich',20)),202)
            if path.path=='/api/config':
                return self.send(r.configure(body))
            if path.path=='/api/decide':
                return self.send(r.decide(body['name'],body['status'],body.get('note')))
            if path.path=='/api/decide-batch':
                return self.send(r.decide_batch(body['names'],body['status']))
            if path.path in ('/api/block-owner','/api/unblock-owner'):
                return self.send(r.block(body['owner'],body.get('reason',''),path.path.endswith('/unblock-owner')))
            if path.path=='/api/add':
                return self.send(r.add(body.get('url') or body.get('name','')))
            if path.path=='/api/stop' and body.get('service')==APP:
                self.send({'stopping':True})
                return self.server.shutdown()
        else:
            params = {k:values[-1] for k,values in parse_qs(path.query).items()}
            if path.path in STATIC:
                file = config.ROOT/'static'/STATIC[path.path]
                mime = {'.js':'text/javascript','.css':'text/css','.html':'text/html'}[file.suffix]
                return self.send(file.read_bytes(),mime=mime)
            if path.path=='/api/overview':
                return self.send(r.read(queries.overview,r.root)|{'service':APP})
            if path.path=='/api/config':
                return self.send(config.public(config.load(r.root)) | {'presets':config.PRESETS})
            if path.path=='/api/repos':
                fields = ('view','category','deploy_tier','q','sort','limit','offset','status')
                args = {k:v for k,v in params.items() if k in fields}
                args['limit'] = max(1,min(200,int(args.get('limit',30))))
                return self.send(r.read(queries.select,**args))
            if path.path=='/api/repo':
                return self.send(r.read(queries.detail,params['name']))
            if path.path=='/api/scan/status':
                return self.send(self.server.progress)
            if path.path=='/api/export/weekly':
                week = r.read(queries.weekly)
                if params.get('format') == 'json':
                    return self.send(week)
                return self.send(exporter.weekly_markdown(week['items'],week['date']).encode(),mime='text/plain')
        self.send({'error':'未找到该接口'},404)

    def do_GET(self):
        try:
            self.route()
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            pass
        except KeyError:
            self.send({'error':'未找到仓库或缺少参数'},404)
        except (TypeError,AttributeError,OverflowError,UnicodeError,json.JSONDecodeError):
            self.send({'error':'参数格式错误'},400)
        except ValueError as err:
            self.send({'error':str(err)},400)
        except Exception:
            self.send({'error':'本地读写失败，请核对数据库或导出文件占用情况'},500)

    do_POST = do_GET


def existing(port,stop=False):
    connection = HTTPConnection(HOST,port,timeout=3)
    try:
        connection.request('GET','/api/overview')
        if json.loads(connection.getresponse().read()).get('service')!=APP:
            return False
        if stop:
            connection.request('POST','/api/stop',json.dumps(dict(service=APP)),{'Content-Type':'application/json'})
            return connection.getresponse().status==200
        return True
    except (ValueError,OSError,AttributeError):
        return False
    finally:
        connection.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--port',type=int)
    p.add_argument('--open',action='store_true')
    p.add_argument('--stop',action='store_true')
    args = p.parse_args()
    port = args.port or config.load()['port']
    if args.stop:
        if not existing(port,True):
            raise SystemExit('没有找到正在运行的雷达服务')
        return
    url = f'http://{HOST}:{port}/'
    try:
        server = Server(Radar(),port)
    except OSError:
        if not existing(port):
            raise
        if args.open:
            webbrowser.open(url)
        return
    with server:
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
