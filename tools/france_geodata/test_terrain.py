import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from shared_terrain import Terrain

class TerrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        tiles=[]
        for index,x in enumerate((0.,2.)):
            xx,yy=np.meshgrid(x+np.arange(4)*.5,2-np.arange(4)*.5)
            a=(100+2*xx+3*yy).astype(np.float32)
            name=f'{index}.npy';np.save(self.root/name,a)
            tiles.append({'array':name,'width':4,'height':4,'first_x':x,'first_y':2.,'resolution_m':.5,'edition':'2025-01-01'})
        p=self.root/'index.json';p.write_text(json.dumps({'crs':'EPSG:2154','product':'MNT','revision':'test','tiles':tiles}))
        self.terrain=Terrain(p)
    def tearDown(self):
        self.terrain.cache.clear();self.tmp.cleanup()
    def test_plane_and_seam(self):
        x=np.array([.5,1.49,1.75,1.999,2.01,3]);y=np.full(x.shape,1.25)
        np.testing.assert_allclose(self.terrain.sample_xy(x,y),100+2*x+3*y,atol=1e-6)
    def test_missing_is_unknown_not_zero(self):
        self.assertTrue(np.isnan(self.terrain.sample_xy(4,1)))
    def test_exact_last_node_does_not_require_unused_neighbour(self):
        self.assertAlmostEqual(float(self.terrain.sample_xy(3.5,.5)),108.5)
    def test_nodata_not_filled_by_surface(self):
        path=self.root/'0.npy';a=np.load(path);a[1,1]=np.nan;np.save(path,a)
        self.assertTrue(np.isnan(self.terrain.sample_xy(.5,1.5)))
    def test_broadcast_and_empty(self):
        self.assertEqual(self.terrain.sample_xy(np.array([]),1).shape,(0,))
        self.assertEqual(self.terrain.sample_xy(np.array([[.5],[1]]),np.array([.5,1])).shape,(2,2))

if __name__=='__main__':unittest.main()
