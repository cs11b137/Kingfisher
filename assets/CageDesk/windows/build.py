"""Build the standalone PowerShell tool with only its runtime dependencies."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import sys

here=Path(__file__).resolve().parent
with ZipFile(sys.argv[1] if len(sys.argv)>1 else 'CageProjects-Windows.zip','w',ZIP_DEFLATED) as z:
    profile=here.parent/'GoldCage.json'
    for path in [here.parent/'portable.py',profile if profile.exists() else here.parent/'legacy_routes.json',
                 *(here/n for n in ('manager.py','Projects.cmd','Projects.ps1','README.md'))]:
        name='CageProjects/'+path.name
        if path.suffix=='.cmd':
            z.writestr(name,path.read_text().replace('\n','\r\n').encode())
        else:
            z.write(path,name)
