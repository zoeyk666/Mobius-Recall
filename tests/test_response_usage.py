"""Synthetic provider responses, without a provider SDK or network access."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from mobius.engine import Engine,Problem,metric
from mobius.recall import Recall
from mobius.response_usage import normalize


RAW=dict(input_tokens=2000,output_tokens=20,total_tokens=2020,
         input_tokens_details=dict(cached_tokens=1000,cache_write_tokens=600,
             cache_write_tokens_details=dict(ttl_30m_tokens=400,ttl_12h_tokens=200)),
         output_tokens_details=dict(reasoning_tokens=5))
FLAT=dict(input_tokens=2000,output_tokens=20,cached_tokens=1000,cache_write_tokens=600,
          ttl_30m_tokens=400,ttl_12h_tokens=200)


class ResponseUsage(unittest.TestCase):
    def test_flat_nested_and_mixed(self):
        raw=deepcopy(RAW)
        self.assertEqual(normalize(raw),FLAT)
        self.assertEqual(raw,RAW)
        self.assertEqual(metric(raw),FLAT)
        self.assertEqual(metric(FLAT),FLAT)
        self.assertEqual(metric(dict(raw,cached_tokens=1000,cost=.25)),dict(FLAT,cost=.25))
        self.assertEqual(metric(dict(cache_write_tokens=7)),dict(cache_write_tokens=7))

    def test_zero_and_unreported_are_distinct(self):
        self.assertEqual(normalize({}),{})
        self.assertEqual(normalize(dict(input_tokens=30,total_tokens=None,cost=None,
            input_tokens_details=dict(cache_write_tokens=None,cached_tokens=0,
                cache_write_tokens_details=dict(ttl_12h_tokens=None)))),
            dict(input_tokens=30,cached_tokens=0))
        self.assertEqual(metric(dict(input_tokens=20,input_tokens_details=None)),dict(input_tokens=20))
        self.assertEqual(normalize(dict(input_tokens=20,input_tokens_details=dict(cached_tokens=0))),
                         dict(input_tokens=20,cached_tokens=0))
        self.assertEqual(normalize(dict(input_tokens=20,input_tokens_details=dict(
            cache_write_tokens_details=dict(ttl_12h_tokens=12)))),dict(input_tokens=20,ttl_12h_tokens=12))
        self.assertEqual(metric(dict(input_tokens=20,cache_write_tokens=10,ttl_30m_tokens=0)),
                         dict(input_tokens=20,cache_write_tokens=10,ttl_30m_tokens=0))

    def test_bad_counts_and_contradictory_reports(self):
        for bad in [None,[],dict(input_tokens_details=[]),
                    dict(input_tokens_details=dict(cache_write_tokens_details='')),
                    dict(input_tokens=True),dict(output_tokens=2.5),dict(total_tokens=False),
                    dict(cached_tokens=0),dict(input_tokens=2,cached_tokens=3),
                    dict(input_tokens=10,cached_tokens=6,cache_write_tokens=5),
                    dict(input_tokens=10,cached_tokens=6,ttl_30m_tokens=3,ttl_12h_tokens=2),
                    dict(RAW,cache_write_tokens=590),dict(RAW,ttl_12h_tokens=201),
                    dict(RAW,total_tokens=2021),dict(RAW,total_tokens=1),
                    dict(input_tokens=10,input_tokens_details=dict(cached_tokens=-1)),
                    dict(input_tokens=10,input_tokens_details=dict(cache_write_tokens=True)),
                    dict(input_tokens_details=dict(cache_write_tokens_details=dict(ttl_12h_tokens=-1))),
                    dict(input_tokens_details=dict(cache_write_tokens=5,
                         cache_write_tokens_details=dict(ttl_12h_tokens=4,ttl_30m_tokens=2))),
                    dict(cost=-1),dict(cost=float('nan'))]:
            with self.subTest(bad=bad):
                self.assertRaises(ValueError,normalize,bad)
                with self.assertRaises(Problem) as caught:metric(bad)
                self.assertEqual(caught.exception.status,400)

    def test_commit_and_cache_statistics(self):
        with tempfile.TemporaryDirectory() as folder:
            engine=Engine(Path(folder)/'fixture.db',Recall({}))
            engine.create_space('a','蓝')
            for i,usage in enumerate([RAW,dict(input_tokens=100),dict(input_tokens=200,cached_tokens=0)]):
                r=engine.recall('a',dict(agent_id='api',query='蓝色小船',request_id=str(i)))
                key=r['receipt_id']
                data=dict(receipt_id=key,status='delivered',answer='在岸边。',usage=usage)
                if i==0:
                    self.assertRaises(Problem,engine.commit,'a',dict(data,usage=dict(RAW,cached_tokens=1)))
                    self.assertEqual(engine.receipt('a',key)['status'],'pending')
                engine.commit('a',data)
                self.assertTrue(engine.commit('a',data)['duplicate'])
                self.assertEqual(engine.receipt('a',key)['usage_main'],FLAT if i==0 else usage)
            stats=engine.dashboard('a')['stats']
            self.assertEqual((stats['replies'],stats['measured'],stats['cached']),(3,2200,1000))
