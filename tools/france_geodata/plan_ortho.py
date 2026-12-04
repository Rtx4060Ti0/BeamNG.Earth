"""Queue native-resolution orthophoto tiles using IGN flight metadata."""
import json
import math
from urllib.parse import urlencode
import france_geodata as g

def main():
    root=g.DEFAULT_ROOT
    plan=json.loads((root/'PLAN_TELECHARGEMENTS.json').read_text(encoding='utf-8'))
    for zone in plan['regions']:
        bbox=zone['bbox_lamb93']
        meta=g.wfs(root,'ORTHOIMAGERY.ORTHOPHOTOS.GRAPHE-MOSAIQUAGE:graphe_bdortho',bbox,zone['name']+'-orthophoto-metadata.geojson')
        props=[f['properties'] for f in meta['features']]
        resolutions=[float(p['res'])/100 for p in props if p.get('res') and float(p['res'])>0]
        if not resolutions: raise RuntimeError('No documented native imagery resolution for '+zone['name'])
        resolution=min(resolutions)
        edition=str(max(p['pva'] for p in props))
        # 500 m tiles stay within the WMS limit at the observed 20 cm resolution.
        # If a finer source appears, decrease spatial tile size, not source detail.
        span=min(500,math.floor(3000*resolution))
        count=0
        for ix in range(math.floor(bbox[0]/span),math.ceil(bbox[2]/span)):
            for iy in range(math.floor(bbox[1]/span),math.ceil(bbox[3]/span)):
                box=[ix*span,iy*span,(ix+1)*span,(iy+1)*span]
                pixels=round(span/resolution)
                params={'SERVICE':'WMS','VERSION':'1.3.0','REQUEST':'GetMap','LAYERS':'ORTHOIMAGERY.ORTHOPHOTOS','STYLES':'','CRS':'EPSG:2154','BBOX':','.join(map(str,box)),'WIDTH':pixels,'HEIGHT':pixels,'FORMAT':'image/jpeg'}
                url=g.API+'/wms-r?'+urlencode(params)
                name=f'ortho_{edition}_{ix}_{iy}_{span}m_{resolution:g}m.jpg'
                details={'provider':'IGN','kind':'measured','license':'Licence Ouverte Etalab 2.0','zone':zone['name'],'edition':edition,'crs':'EPSG:2154','bbox':box,'grid_spacing_m':resolution,'format':'JPEG WMS with georeferencing in sidecar','flight_metadata':props,'note':'Rendered at finest documented source resolution; no claim of facade coverage'}
                g.add_asset(root,'ORTHOPHOTO',url,f'sources/IGN/ORTHOPHOTO/{edition}/{name}',details,priority=20)
                count+=1
        print(json.dumps({'zone':zone['name'],'ortho_tiles':count,'resolution_m':resolution,'edition':edition}))

if __name__=='__main__':main()
