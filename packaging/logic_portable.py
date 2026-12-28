"""QQ Daddy Logic offline helper for machines without the Windows CLI."""
import json
import sys
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

from logic_project import check_fields, execute, location, need
from logic_import import fingerprint

with zipfile.ZipFile(sys.argv[0]) as z:
    catalog = json.loads(z.read('tools.json'))
VERSION = catalog['version']
TOOLS = catalog['tools']
OPS = dict(logic_create='logic.create',logic_import='logic.import',logic_edit_notes='logic.notes',
           project_summary='summary',project_query='query',project_apply_copy='apply')


def run(q):
    need(type(q) is dict and q.get('op') in OPS.values(),'Unknown Logic operation')
    if q['op']=='summary' and Path(q['source']).suffix.lower()=='.dawproject':
        check_fields(q,['source'])
        path = location(q['source'],'.dawproject')
        return dict(version=VERSION,format='DAWproject',source_sha256=fingerprint(path),scope='hash_only')
    return execute(q,VERSION)


def reply(req):
    if not isinstance(req,dict) or req.get('jsonrpc')!='2.0' or type(req.get('method')) is not str:
        return dict(id=None,jsonrpc='2.0',error=dict(code=-32600,message='Invalid request'))
    if 'id' not in req:return None
    r = dict(id=req['id'],jsonrpc='2.0')
    method = req['method']
    params = req.get('params',{})
    if not isinstance(params,dict):return dict(r,error=dict(code=-32602,message='Invalid parameters'))
    if method=='initialize':
        proto = params.get('protocolVersion')
        result = dict(protocolVersion=proto if proto in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25') else '2025-06-18',
                      capabilities=dict(tools={}),serverInfo=dict(name='qq-daddy-logic',version=VERSION),
                      instructions='Saved Logic projects only. Use a new .logicx destination. Verify in Logic.')
    elif method=='tools/list':result = dict(tools=TOOLS)
    elif method=='ping':result = {}
    elif method=='tools/call':
        try:
            name,args = params['name'],params.get('arguments',{})
            spec = next(t['inputSchema'] for t in TOOLS if t['name']==name)
            need(type(args) is dict and set(spec['required'])<=args.keys()<=spec['properties'].keys(),
                 'Invalid arguments')
            if name=='project_formats':
                data = dict(scope='saved_files',formats=[dict(suffix='.logicx',access='mapped_copy'),
                            dict(suffix='.dawproject',access='hash_and_import_only')])
            else:
                with redirect_stdout(sys.stderr):
                    data = run(dict(args,op=OPS[name]))
            result = dict(content=[dict(type='text',text=json.dumps(data,ensure_ascii=False,allow_nan=False))],
                          structuredContent=data)
        except Exception as e:
            result = dict(isError=True,content=[dict(type='text',text=str(e) or 'Unsupported Logic tool or project')])
    else:return dict(r,error=dict(code=-32601,message='Unknown method'))
    return dict(r,result=result)


def main():
    args = sys.argv[1:]
    if args==['--daw-mcp']:
        for line in sys.stdin.buffer:
            try:response = reply(json.loads(line))
            except (ValueError,RecursionError):
                response = dict(id=None,jsonrpc='2.0',error=dict(code=-32700,message='Parse error'))
            if response is not None:print(json.dumps(response,allow_nan=False),flush=True)
        return 0
    if len(args)==2 and args[0]=='--project-api':
        try:
            src = sys.stdin.buffer.read() if args[1]=='-' else Path(args[1]).read_bytes()
            with redirect_stdout(sys.stderr):
                data = run(json.loads(src.decode('utf-8-sig')))
            print(json.dumps(data,allow_nan=False))
            return 0
        except Exception as exc:
            print(json.dumps(dict(error=str(exc))))
            return 1
    print('QQ Daddy Logic '+VERSION+'  --daw-mcp | --project-api <request.json or ->')
    return 0 if args in ([],['--version']) else 2


if __name__=='__main__':
    raise SystemExit(main())
