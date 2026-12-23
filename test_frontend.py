import pathlib
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser

class ScriptExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script=False
        self.parts=[]
        self.current=[]
    def handle_starttag(self,tag,attrs):
        if tag=="script": self.in_script=True
    def handle_endtag(self,tag):
        if tag=="script" and self.in_script:
            self.parts.append("".join(self.current))
            self.current=[]
            self.in_script=False
    def handle_data(self,data):
        if self.in_script:self.current.append(data)

class FrontendSyntaxTests(unittest.TestCase):
    def test_inline_javascript_parses(self):
        node=shutil.which("node")
        if not node:self.skipTest("Node.js is unavailable")
        parser=ScriptExtractor()
        parser.feed(pathlib.Path("static/index.html").read_text(encoding="utf-8"))
        self.assertTrue(parser.parts,"No inline JavaScript found")
        for script in parser.parts:
            with tempfile.NamedTemporaryFile("w",suffix=".js",encoding="utf-8") as f:
                f.write(script);f.flush()
                result=subprocess.run([node,"--check",f.name],capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)

if __name__=="__main__":unittest.main()
