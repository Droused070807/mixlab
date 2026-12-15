from unittest import TestCase
from unittest.mock import patch

from . import taste
from .compatibility import rank
from .test_compatibility import recording


def example(a,b,rating):
    return dict(a=a,b=b,rating=rating,classic=.75,features=dict.fromkeys(taste.FEATURES,.75))


class TasteTests(TestCase):
    def test_disjoint_in_both_directions(self):
        test = [example('a','b',4),example('a','c',2)]
        train = [example(str(n),str(n+1),3) for n in range(10)]
        rows = test + train + [example('z','a',4),example('c','y',3),example('z','b',3)]
        self.assertEqual(taste.disjoint(rows,{'a','b','c'}),train)
        self.assertEqual(taste.evaluate(rows)['comparisons'][0]['train'],10)
        self.assertIsNone(taste.fit(train[:-1]))

    def test_decline_and_override(self):
        model = taste.fit([example(str(n),'x',2) for n in range(10)])
        a,b = recording('a'),recording('b')
        with patch('audio_engine.taste.current',return_value=model), patch(
                'audio_engine.compatibility.model_scores',return_value={'CLAP':.5,'EffNet':.5}):
            self.assertEqual(rank(a,[b],{})[0]['engine'],'classic')
            row = rank(a,[b],{},'personal')[0]
            self.assertEqual(row['engine'],'personal')
            self.assertFalse(row['eligible'])
            self.assertTrue(rank(a,[b],{'a:b':'like'},'personal')[0]['eligible'])
            self.assertFalse(rank(a,[b],{'a:b':'avoid'},'personal')[0]['eligible'])
            self.assertFalse(rank(a,[recording('b',.75)],{'a:b':'like'},'personal')[0]['eligible'])
