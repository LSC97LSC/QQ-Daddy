"""Check the packaged macOS CLI in a Unicode path before signing the application."""
import json
from pathlib import Path
import subprocess
import sys
import zipfile

cli, directory = Path(sys.argv[1]), Path(sys.argv[2]) / '跨平台回读'
directory.mkdir()
def run(**request):
    data=subprocess.check_output([str(cli),'--project-api','-'],input=json.dumps(request).encode())
    result=json.loads(data)
    if result['version']!='1.5.44':
        raise ValueError('Expected QQ Daddy CLI 1.5.44')
    return result

source=directory/'第六小节.dawproject'
with zipfile.ZipFile(source,'w') as package:
    package.writestr('project.xml','<Project version="1.0"><Structure><Track id="track1" name="Keys"/></Structure></Project>')
    package.writestr('media/原音',b'unchanged')
result=run(op='query',source=str(source),kind='track')
item=result['items'][0]
output=directory/'修改.dawproject'
run(op='apply',source=str(source),source_sha256=result['source_sha256'],destination=str(output),
    changes=[dict(id=item['id'],parameter='name',expect='Keys',value='钢琴')])
if run(op='query',source=str(output),kind='track')['items'][0]['values']['name']!='钢琴':
    raise ValueError('中文轨道名称回读失败')
with zipfile.ZipFile(output) as package:
    assert package.read('media/原音')==b'unchanged'
print('1.5.44 packaged DAWproject CLI read/write passed for a Unicode track and embedded media',flush=True)


# Smoke-test RPP file operations without invoking or installing REAPER on CI.
base=directory/'离线.rpp'
target=directory/'音量.rpp'
run(op='reaper.create',destination=str(base),tracks=[dict(name='鼓',items=[
    dict(type='midi',length_ticks=960,events=[dict(kind='note',pitch=60,velocity=64,
                                                  channel=1,start_tick=0,duration_ticks=240)])])])
hit=run(op='query',source=str(base),kind='note')
note=hit['items'][0]
run(op='reaper.events',source=str(base),destination=str(target),source_sha256=hit['source_sha256'],
    changes=[dict(id=note['id'],parameter='velocity',expect=64,value=96)],
    insert=[dict(kind='cc',clip_id=note['values']['clip_id'],start_tick=0,channel=1,controller=11,value=80),
            dict(kind='automation',track=note['track'],lane='volume',seconds=0,value=0.5)])
assert run(op='query',source=str(target),kind='note')['items'][0]['values']['velocity']==96
assert run(op='query',source=str(target),kind='automation')['items'][0]['values']['value']==0.5
assert run(op='query',source=str(target),kind='cc')['items'][0]['values']['value']==80
assert run(op='summary',source=str(base))['source_sha256']==hit['source_sha256']
print('Packaged RPP create, edit and readback passed',flush=True)
