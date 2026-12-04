import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import france_geodata as g

class Response:
    def __init__(self,status,body,headers):
        self.status_code=status; self.body=body; self.headers=headers
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def iter_content(self,n): yield self.body

class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.data=b'II*\x00'+b'pixeldata'*100
        self.key=g.add_asset(self.root,'LIDAR_HD_MNT','https://data.geopf.fr/test','sources/tile.tif',{},len(self.data))
        with g.connect(self.root) as db: self.row=dict(db.execute('SELECT * FROM assets').fetchone())
        self.dest=self.root/'sources/tile.tif'; self.dest.parent.mkdir()
        self.part=self.dest.with_name('tile.tif.part')
    def tearDown(self): self.tmp.cleanup()
    def seed_partial(self,body):
        self.part.write_bytes(body)
        g.atomic_json(self.dest.with_name('tile.tif.part.source.json'),{'url':self.row['url'],'etag':'"v1"'})
    def test_range_resume_and_reuse(self):
        cut=100; self.seed_partial(self.data[:cut])
        response=Response(206,self.data[cut:],{'Content-Range':f'bytes {cut}-{len(self.data)-1}/{len(self.data)}','ETag':'"v1"'})
        with patch.object(g,'request',return_value=response) as req:
            g.download_one(self.root,self.row,0)
            self.assertEqual(req.call_args.kwargs['headers']['Range'],'bytes=100-')
            self.assertEqual(req.call_args.kwargs['headers']['If-Range'],'"v1"')
        self.assertEqual(self.dest.read_bytes(),self.data)
        with patch.object(g,'request',side_effect=AssertionError('Must not redownload')):
            self.assertIn('reused',g.download_one(self.root,self.row,0))
    def test_server_ignores_range_restarts_without_append(self):
        self.seed_partial(b'obsolete')
        with patch.object(g,'request',return_value=Response(200,self.data,{'Content-Length':str(len(self.data))})):
            g.download_one(self.root,self.row,0)
        self.assertEqual(self.dest.read_bytes(),self.data)
    def test_wrong_range_not_appended(self):
        self.seed_partial(self.data[:100])
        with patch.object(g,'request',return_value=Response(206,b'x',{'Content-Range':f'bytes 0-0/{len(self.data)}'})):
            with self.assertRaises(ValueError):g.download_one(self.root,self.row,0)
        self.assertFalse(self.dest.exists()); self.assertEqual(self.part.read_bytes(),self.data[:100])
    def test_truncated_response_not_published(self):
        with patch.object(g,'request',return_value=Response(200,self.data[:20],{'Content-Length':str(len(self.data))})):
            with self.assertRaises(ValueError):g.download_one(self.root,self.row,0)
        self.assertFalse(self.dest.exists())
    def test_error_document_not_published(self):
        bad=b'<ServiceException>'+b' '*(len(self.data)-18)
        self.row['size_expected']=len(bad)
        with patch.object(g,'request',return_value=Response(200,bad,{'Content-Length':str(len(bad))})):
            with self.assertRaises(ValueError):g.download_one(self.root,self.row,0)
        self.assertFalse(self.dest.exists())
    def test_free_space_reserve(self):
        with patch.object(g,'request',return_value=Response(200,self.data,{'Content-Length':str(len(self.data))})):
            with self.assertRaises(OSError):g.download_one(self.root,self.row,10**18)
        self.assertFalse(self.dest.exists())
    def test_no_overwrite_of_unverified_file(self):
        self.dest.write_bytes(b'user-file')
        with self.assertRaises(RuntimeError):g.download_one(self.root,self.row,0)
        self.assertEqual(self.dest.read_bytes(),b'user-file')
    def test_path_escape(self):
        with self.assertRaises(ValueError):g.safe_path(self.root,'../outside')

if __name__=='__main__': unittest.main()
