import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from pyproj import Transformer
from shapely.geometry import Point
from shapely import to_wkb
from source_context import gpkg_geometry,query_layer,imagery,owned

class SourceContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def gpkg(self,spatial_index=True):
        p=self.root/'source.gpkg';db=sqlite3.connect(p)
        db.executescript('CREATE TABLE gpkg_geometry_columns(table_name,column_name,srs_id); INSERT INTO gpkg_geometry_columns VALUES ("batiment","geom",4326); CREATE TABLE batiment(fid INTEGER PRIMARY KEY,geom BLOB,nom TEXT);')
        if spatial_index:db.execute('CREATE VIRTUAL TABLE rtree_batiment_geom USING rtree(id,minx,maxx,miny,maxy)')
        for i,(x,y) in enumerate([(4.41610,45.42812),(4.41620,45.42812),(4.42,45.42812)],1):
            db.execute('INSERT INTO batiment VALUES (?,?,?)',(i,b'GP\x00\x01'+struct.pack('<i',4326)+to_wkb(Point(x,y)),'building'+str(i)))
            if spatial_index:db.execute('INSERT INTO rtree_batiment_geom VALUES (?,?,?,?,?)',(i,x,x,y,y))
        db.commit();db.close();return p
    def test_geo_envelope_parsing(self):
        b=b'GP\x00\x03'+struct.pack('<i',4326)+struct.pack('<dddd',1,1,2,2)+to_wkb(Point(1,2))
        self.assertEqual(list(gpkg_geometry(b).coords),[(1,2)])
        with self.assertRaises(ValueError):gpkg_geometry(b'not a geopackage')
    def test_wgs84_spatial_query_and_limit(self):
        p=self.gpkg();x,y=Transformer.from_crs(4326,2154,always_xy=True).transform(4.41610,45.42812)
        r=query_layer(p,'batiment',x,y,100,limit=1)
        self.assertEqual(r['matched_count'],2);self.assertEqual(len(r['features']),1)
        self.assertEqual(r['features'][0]['properties']['nom'],'building1')
        self.assertTrue(r['features_truncated']);self.assertFalse(r['count_is_lower_bound'])
    def test_candidate_budget_is_explicit(self):
        p=self.gpkg();x,y=Transformer.from_crs(4326,2154,always_xy=True).transform(4.41610,45.42812)
        self.assertTrue(query_layer(p,'batiment',x,y,100,candidate_limit=1)['count_is_lower_bound'])
    def test_missing_index_refuses_full_scan(self):
        p=self.gpkg(False)
        with self.assertRaisesRegex(ValueError,'full scan refused'):query_layer(p,'batiment',810000,6480000,500)
    def test_finest_native_then_date_and_real_footprint(self):
        runtime=self.root/'runtime';runtime.mkdir()
        images=[{'bounds':[0,0,10,10],'acquisition':date,'native_pixel_m':res} for date,res in [('2024',.2),('2018',.05),('2019',.05)]]
        p=runtime/'images.json';p.write_text(json.dumps({'revision':'abc','images':images}),encoding='utf-8')
        (runtime/'imagery-current.json').write_text(json.dumps({'path':str(p)}),encoding='utf-8')
        r=imagery(self.root,5,5)
        self.assertEqual(r['preferred']['acquisition'],'2019');self.assertEqual(r['preferred']['native_pixel_m'],.05)
        self.assertEqual(len(r['alternatives']),2)
        self.assertFalse(imagery(self.root,10,5)['available'])
    def test_manifest_path_cannot_escape(self):
        with self.assertRaises(ValueError):owned(self.root,self.root/'..'/'outside.json')

if __name__=='__main__':unittest.main()
