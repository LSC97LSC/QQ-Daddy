"""Offline PTX transition and gain regression tests. No Pro Tools installation required."""
from pathlib import Path
import sys
import unittest

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ptx_details import fade,bind_fades
from ptx_ace import curve,envelope,print_mix


class Edits(unittest.TestCase):
    def test_edges(self):
        def record(s):
            return fade(bytes.fromhex('2f260000000000'+s))
        definitions=[record('2000003f2c0302'),record('220000f50ef50e0202'),
                     record('210000c58a010102')]
        self.assertEqual(definitions,[(0,11327,3,2),(3829,3829,2,2),(197,394,1,2)])
        a,b,c={},{},{}
        missed=bind_fades([(0,15000,a),(15000,2000,b),(17000,9000,c)],
                          [(0,0),(15000,1),(17000,2),(25000,0)],definitions)
        self.assertEqual(missed,1)
        self.assertEqual(a['in'][:2],(0,11327))
        self.assertEqual(a['out'][:2],(11171,15000))
        self.assertEqual(b['out'],c['in'])
        self.assertEqual(c['in'][:2],(16803,17197))

    def test_audio_automation(self):
        c=curve([(0,-9.),(100,-9.),(101,-6.),(103,-6.)],100,103)
        t=curve([(0,0.),(10000,-5.),(10003,-2.)],10000,10003)
        samples=np.ones((4,2))
        y=np.vstack([envelope(samples[k:k+2],k,([c,c],t,-14.)) for k in (0,2)])
        np.testing.assert_allclose(20*np.log10(y[:,0]),[0,4,5,6],atol=1e-9)
        np.testing.assert_array_equal(y[:,0],y[:,1])

    def test_print(self):
        a=np.ones((101,1))
        left=print_mix(a.copy(),0,(-1,False,0,101,101,2,2))
        right=print_mix(a.copy(),0,(1,False,101,0,101,2,2))
        np.testing.assert_allclose(left[:,0]**2+right[:,1]**2,1,atol=1e-10)
        np.testing.assert_allclose([left[0,1],right[-1,0],left[-1,0],right[0,1]],0,atol=1e-12)
        self.assertFalse(print_mix(a.copy(),0,(0,True,0,0,101,1,1)).any())


if __name__=='__main__':
    unittest.main()

