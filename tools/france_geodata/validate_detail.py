"""Validate native imagery and sampled LiDAR; publish a read-only source manifest."""
import json
import hashlib
import math
from pathlib import Path
import numpy as np
import rasterio
from rasterio.windows import Window
import laspy
from PIL import Image
import france_geodata as g

def build(root):
    with g.connect(root) as db:
        rows=[dict(r) for r in db.execute("SELECT * FROM assets WHERE status='downloaded' AND dataset IN ('CRAIG_PCRS_5CM','ORTHOPHOTO','CRAIG_LIDAR_2021') ORDER BY relpath")]
    images=[];clouds=[]
    for row in rows:
        path=g.safe_path(root,row['relpath']);meta=json.loads(row['metadata'])
        if path.stat().st_size!=row['bytes_done'] or g.sha256(path)!=row['sha256']:
            raise ValueError('Downloaded source changed: '+str(path))
        if row['dataset']=='CRAIG_LIDAR_2021':
            with laspy.open(path) as src:
                h=src.header
                if h.point_count!=meta['points']:raise ValueError('LiDAR point count changed')
                points=src.read_points(min(20000,h.point_count))
                codes,counts=np.unique(np.asarray(points.classification),return_counts=True)
                clouds.append({'source':row['relpath'],'sha256':row['sha256'],'points':h.point_count,
                    'density_points_m2':meta['density_points_m2'],'bounds':meta['bounds'],
                    'header_crs':str(h.parse_crs()),'sample_points':len(points),
                    'sample_class_counts':dict(zip(map(str,codes),map(int,counts))),
                    'ground_use':'not enabled; first-point sample is not a full classification/accuracy audit',
                    'date':meta['edition']})
            continue
        bounds=meta.get('bounds',meta.get('bbox'))
        resolution=meta['grid_spacing_m']
        if row['dataset']=='CRAIG_PCRS_5CM':
            with rasterio.open(path) as src:
                if src.crs.to_epsg()!=2154 or src.count!=3 or not np.allclose(src.res,[resolution]*2,atol=1e-8,rtol=0):
                    raise ValueError('Unexpected native PCRS raster '+str(path))
                if not np.allclose(list(src.bounds),bounds,atol=.01,rtol=0):raise ValueError('PCRS footprint mismatch')
                if src.width!=4000 or src.height!=4000:raise ValueError('Unexpected PCRS size')
                samples=[src.read(window=Window(x,y,32,32)) for x,y in [(0,0),(1984,1984),(3968,3968)]]
                if any(a.shape!=(3,32,32) for a in samples):raise ValueError('PCRS sample failed')
        else:
            with Image.open(path) as im:
                if im.size!=(round((bounds[2]-bounds[0])/resolution),round((bounds[3]-bounds[1])/resolution)):
                    raise ValueError('IGN imagery native resolution/extent mismatch')
                im.verify()
        images.append({'path':row['relpath'],'sha256':row['sha256'],'provider':meta['provider'],
            'dataset':row['dataset'],'bounds':bounds,'crs':'EPSG:2154','native_pixel_m':resolution,
            'acquisition':meta.get('date_acquisition',meta.get('edition')),'zone':meta['zone'],
            'source_url':row['url'],'license':meta['license'],'kind':'documented source imagery'})
    revision=hashlib.sha256(json.dumps(images,sort_keys=True).encode()).hexdigest()
    manifest=root/'runtime'/('imagery-'+revision+'.json')
    g.atomic_json(manifest,{'revision':revision,'selection':'smallest native pixel first, newest acquisition breaks ties; retain recent coarser alternatives','images':images})
    g.atomic_json(root/'runtime/imagery-current.json',{'path':str(manifest),'revision':revision})
    report={'at':g.now(),'imagery_files':len(images),'imagery_revision':revision,
        'verification':'SHA256/size for every source; TIFF CRS/resolution/footprints and three decoded windows; JPEG verification; LAS header and first 20000 classified points per cloud',
        'lidar':clouds,'game_imagery_integration':'not enabled by this validation','game_test':'not_run'}
    g.atomic_json(root/'reports/detail-validation.json',report)
    print(json.dumps({'imagery_files':len(images),'lidar_files':len(clouds),'classification_samples':[c['sample_class_counts'] for c in clouds],'manifest':str(manifest)}))

if __name__=='__main__':build(g.DEFAULT_ROOT)
