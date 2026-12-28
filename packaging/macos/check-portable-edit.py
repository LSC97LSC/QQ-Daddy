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
    if result['version']!='1.4.64':
        raise ValueError('Expected QQ Daddy CLI 1.4.64')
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
print('1.4.64 packaged DAWproject CLI read/write passed for a Unicode track and embedded media',flush=True)

