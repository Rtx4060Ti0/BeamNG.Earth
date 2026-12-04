"""Extract checked IGN archives into owned staging directories, then publish."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import sqlite3
import subprocess
import sys
import france_geodata as g

ZIP=Path(r'C:\Program Files\7-Zip\7z.exe')

def archive_info(path):
    result=subprocess.run([str(ZIP),'l','-slt','-sccUTF-8',str(path)],check=True,capture_output=True,encoding='utf-8')
    listing=result.stdout.split('\n----------\n',1)[1]
    files=[]
    for block in listing.split('\n\n'):
        fields=dict(line.split(' = ',1) for line in block.splitlines() if ' = ' in line)
        if 'Path' not in fields:continue
        relative=PureWindowsPath(fields['Path'])
        if relative.is_absolute() or relative.drive or '..' in relative.parts:
            raise ValueError('Unsafe archive entry: '+fields['Path'])
        files.append({'path':fields['Path'],'size':int(fields.get('Size','0')),'directory':fields.get('Folder')=='+' or fields.get('Attributes','').startswith('D')})
    return files

def extract(root, dataset):
    with g.connect(root) as db:
        rows=[dict(x) for x in db.execute('SELECT * FROM assets WHERE dataset=? ORDER BY relpath',(dataset,))]
    groups={}
    for row in rows:
        if re_archive(row['relpath']):groups.setdefault(str(Path(row['relpath']).parent),[]).append(row)
    reports=[]
    for group,parts in groups.items():
        if any(p['status']!='downloaded' for p in parts):
            print(json.dumps({'waiting_for_archive':group}),flush=True);continue
        first=g.safe_path(root,parts[0]['relpath'])
        if not (first.name.endswith('.7z') or first.name.endswith('.7z.001')):raise ValueError('Missing first archive volume')
        signature=hashlib.sha256(''.join(p['sha256'] for p in parts).encode()).hexdigest()
        target=root/'sources'/'IGN'/dataset/'extracted'/signature
        receipt=target/'EXTRACTION.json'
        if receipt.exists():
            report=json.loads(receipt.read_text(encoding='utf-8'));reports.append(report)
            print(json.dumps({'reused_extraction':str(target)}),flush=True);continue
        files=archive_info(first)
        required=sum(f['size'] for f in files)
        if shutil.disk_usage(root).free < required+150*1024**3:raise OSError('Insufficient extraction space plus 150 GiB reserve')
        partial=target.with_name(target.name+'.extracting')
        partial.mkdir(parents=True,exist_ok=True)
        if not partial.resolve().is_relative_to((root/'sources'/'IGN'/dataset/'extracted').resolve()):raise ValueError('Invalid extraction root')
        marker=partial/'OWNED_EXTRACTION.json'
        if any(partial.iterdir()) and not marker.exists():raise ValueError('Unowned extraction folder retained')
        g.atomic_json(marker,{'archive_sha256_sequence':signature,'created_by':'FranceGeodata','source':group})
        print(json.dumps({'extracting':str(first),'output':str(partial),'expanded_bytes':required}),flush=True)
        logdir=root/'logs';logdir.mkdir(exist_ok=True)
        with (logdir/(dataset+'-'+signature[:12]+'-extraction.log')).open('a',encoding='utf-8') as log:
            # Only overwrite files in this job-owned, unpublished staging folder.
            subprocess.run([str(ZIP),'x','-y','-aoa','-mmt2','-bsp0','-sccUTF-8','-o'+str(partial),str(first)],check=True,stdout=log,stderr=subprocess.STDOUT)
        for f in files:
            if not f['directory']:
                path=g.safe_path(partial,f['path'])
                if not path.is_file() or path.stat().st_size!=f['size']:raise ValueError('Extracted size mismatch: '+str(path))
        databases=[]
        for f in files:
            if f['path'].lower().endswith('.gpkg'):
                p=g.safe_path(partial,f['path'])
                db=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
                try:
                    # Archive extraction has already checked CRC for every byte.
                    # Query metadata now; full SQLite page checks are a separate audit.
                    layers=db.execute('SELECT table_name,data_type,srs_id,min_x,min_y,max_x,max_y FROM gpkg_contents').fetchall()
                    geometry=db.execute('SELECT table_name,column_name,geometry_type_name,srs_id,z,m FROM gpkg_geometry_columns').fetchall()
                finally:db.close()
                databases.append({'relative_path':f['path'],'bytes':f['size'],'layers':layers,'geometry_columns':geometry})
        report={'dataset':dataset,'directory':str(target),'archive_source':group,'archive_signature':signature,
            'expanded_bytes':required,'file_count':len(files),'geopackages':databases,'at':g.now(),
            'validation':'7-Zip extraction exit 0 with CRC checks; all extracted lengths checked; GeoPackage metadata readable. No game validation.'}
        g.atomic_json(partial/'EXTRACTION.json',report)
        target.parent.mkdir(parents=True,exist_ok=True)
        partial.rename(target)
        reports.append(report)
    g.atomic_json(root/'reports'/(dataset.lower()+'-extraction.json'),reports)
    if dataset=='BDTOPO' and reports:
        g.atomic_json(root/'runtime'/'national-topo.json',reports)
    return reports

def re_archive(path):
    return path.endswith('.7z') or '.7z.' in path

if __name__=='__main__':
    datasets=sys.argv[1:] or ['OCSGE','BDTOPO']
    for name in datasets:
        print(json.dumps(extract(g.DEFAULT_ROOT,name),indent=2),flush=True)
