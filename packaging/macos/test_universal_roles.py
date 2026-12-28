"""Portable checks for the Universal download boundary. No signing or GUI assumptions."""
from copy import deepcopy
import unittest
from universal_zip import filenames, roles, PAYLOADS, payload_keys, validate_split, validate_inputs


class Case(unittest.TestCase):
    def setUp(self):
        self.modes={mode:dict(app=title+'.app',data=payload_keys(mode)) for mode,title in roles.items()}

    def test_roles(self):
        validate_split(self.modes)
        self.assertEqual({k:len(v) for k,v in PAYLOADS.items()},dict(full=2,lite=2,resources=9))
        self.assertEqual(len(set().union(*PAYLOADS.values())),13)
        for role in roles:
            self.assertNotIn('complete',filenames[role].lower())
            self.assertIn('Universal',filenames[role])
        self.assertEqual(set(PAYLOADS['full']),{'full-arm64','full-x86_64'})
        self.assertEqual(set(PAYLOADS['lite']),{'lite-arm64','lite-x86_64'})

    def test_reject_duplicate_missing_and_unexpected_roles(self):
        for role in ('complete','external'):
            with self.assertRaises(ValueError):
                validate_split(dict(self.modes,**{role:self.modes['full']}))
        for role,other in (('full','resources'),('lite','full'),('resources','full')):
            meta=deepcopy(self.modes)
            meta[role]['data'].append(meta[other]['data'][0])
            with self.assertRaises(ValueError):
                validate_split(meta)
            meta=deepcopy(self.modes)
            meta[role]['data'].pop()
            with self.assertRaises(ValueError):
                validate_split(meta)
            meta=deepcopy(self.modes)
            meta[role]['data']*=2
            with self.assertRaises(ValueError):
                validate_split(meta)

    def test_reject_stale_apps_and_unknown_components(self):
        sample={k:{'name':'synthetic-1.5.38-macOS-'+k} for group in PAYLOADS.values() for k in group}
        validate_inputs(sample)
        with self.assertRaises(ValueError):
            validate_inputs(dict(sample,unknown={}))
        sample['lite-x86_64']['name']='synthetic-1.5.5-macOS-x86_64.pkg'
        with self.assertRaises(ValueError):
            validate_inputs(sample)


if __name__=='__main__':
    unittest.main()
