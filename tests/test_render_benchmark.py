import struct
import wave
from scripts.render_benchmark import metrics
from scripts.benchmark_phase2 import summarize


def test_pcm_metrics(tmp_path):
    path = tmp_path / "test.wav"
    with wave.open(str(path), "wb") as w:
        w.setparams((2,2,8000,0,"NONE","not compressed"))
        w.writeframes(struct.pack("<hh",32767,-32768)*8000)
    result = metrics(path)
    assert result["seconds"] == 1
    assert result["fullScaleSamples"] == 16000
    assert result["samplePeakDbFS"] == 0
    assert len(result["oneSecondRmsDbFS"]) == 1


def test_summary_retains_abstentions():
    result = summarize([{"baseline":{"status":"planned","timing":{"status":"comparable","p95Ms":20}},
                         "challenger":{"status":"planned","timing":{"status":"comparable","p95Ms":10}}},
                        {"baseline":{"status":"planned"},"challenger":{"status":"unavailable"}}])
    assert result["pairs"] == 2
    assert result["challenger"]["planned"] == 1
    assert result["pairedComparable"] == 1
    assert result["meanPairedDriftDeltaMs"] == -10
