import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
import tifffile

from benchmarks.lens_blur_panel_study import blind, paired


class PanelStudyTests(unittest.TestCase):
    def test_dummy_counterbalance_and_metadata(self):
        with TemporaryDirectory() as work:
            tmp=Path(work)
            left,right=tmp/'left',tmp/'right'
            left.mkdir()
            right.mkdir()
            scenes=[dict(id=f'S{i:02d}') for i in range(30)]
            for i,q in enumerate(scenes):
                name=q['id']+'.tif'
                for folder,val in ((left,i+7),(right,i+70)):
                    tifffile.imwrite(folder/name,np.full((16,24,3),val,dtype='H'),
                                     photometric='rgb',description='dummy')
            key=blind(scenes,left,right,tmp/'out',seed=778)
            self.assertEqual(Counter(x['first'] for x in key),{'L':15,'R':15})
            for item in key:
                p=tmp/'out'/'viewer'/(item['trial']+'-a.tif')
                a,profile=paired(p)
                self.assertEqual(a[0,0,0],int(item['scene'][1:])+(7 if item['first']=='L' else 70))
                with Image.open(p) as img:
                    self.assertNotIn(270,img.tag_v2)
            with self.assertRaises(FileExistsError):
                blind(scenes,left,right,tmp/'out')

    def test_reject_different_depth_dimensions_or_profile(self):
        with TemporaryDirectory() as work:
            p=Path(work)/'test.tif'
            for a,profile in ((np.zeros((2,5,3),'B'),None),(np.zeros((3,8,3),'H'),None),
                              (np.zeros((2,5,3),'H'),b'inconsistent')):
                tifffile.imwrite(p,a,photometric='rgb',iccprofile=profile)
                with self.assertRaises(ValueError):
                    paired(p,((2,5,3),None))
