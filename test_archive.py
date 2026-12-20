import datetime as dt, gzip, json, subprocess, tempfile, unittest
from pathlib import Path
import archive

def sample(day, failed=False):
    rows=''.join(f'<tr><td>T{i}</td><td>{day if i or not failed else "2026-12-17"}</td>'+('<td>100</td>'*5)+'</tr>' for i in range(40))
    return (f'<!doctype html><html><h1>米国市場 日次チャート</h1><p>更新時刻（日本時間）: test | 対象営業日: {day} | 取得済み 40/40 | 取得失敗（キャッシュ使用含む）: {"T0" if failed else "なし"}</p><table>{rows}</table><div class="plotly-graph-div"></div></html>').encode()

class ArchiveTests(unittest.TestCase):
    def test_roundtrip_duplicate_and_prune(self):
        with tempfile.TemporaryDirectory() as t:
            f=Path(t); e={}; today=dt.date(2026,12,20)
            bad=sample("2026-12-18",True); good=sample("2026-12-18")
            self.assertTrue(archive.add_snapshot(f,e,bad,today))
            self.assertEqual(e["2026-12-18"]["status"],"partial")
            self.assertTrue(archive.add_snapshot(f,e,good,today))
            self.assertFalse(archive.add_snapshot(f,e,bad,today))
            self.assertEqual(gzip.decompress((f/"2026-12-18.html.gz").read_bytes()),good)
            self.assertTrue(archive.add_snapshot(f,e,sample("2023-12-20"),today))
            archive.prune(f,e,dt.date(2026,12,21))
            self.assertNotIn("2023-12-20",e)
            archive.write_index(f,e,today)
            self.assertEqual(archive.load_index(f),e)
    def test_bad_html_and_leap(self):
        self.assertEqual(archive.cutoff_date(dt.date(2028,2,29)),dt.date(2025,2,28))
        with self.assertRaises(ValueError): archive.inspect_html(b"<html>error</html>")
    def test_git_snapshot(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t); remote=p/"remote"; repo=p/"repo"; folder=p/"archive"; folder.mkdir()
            subprocess.run(["git","init","--bare",str(remote)],check=True,capture_output=True)
            subprocess.run(["git","init",str(repo)],check=True,capture_output=True)
            subprocess.run(["git","-C",str(repo),"remote","add","origin",str(remote)],check=True)
            now=dt.date(2026,12,20); e={}
            archive.add_snapshot(folder,e,sample("2026-12-18"),now)
            archive.write_index(folder,e,now)
            archive.persist(repo,folder,"")
            read=p/"read";read.mkdir(); old=archive.retrieve(repo,read)
            self.assertEqual(archive.load_index(read),e)
            archive.add_snapshot(read,e,sample("2026-12-17"),now)
            archive.write_index(read,e,now)
            archive.persist(repo,read,old)
            commits=subprocess.check_output(["git","-C",str(remote),"rev-list","--count","archive-data"],text=True).strip()
            self.assertEqual(commits,"1")

if __name__=="__main__": unittest.main()
