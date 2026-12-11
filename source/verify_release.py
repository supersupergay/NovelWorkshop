"""Verify PE structure, icon resources and the packaged application entry point."""
import hashlib
import io
import marshal
from pathlib import Path
import struct
import sys
import tempfile
from xml.etree import ElementTree
from zipfile import ZipFile
from build_windows import read_archive
from page import render

exe = Path(sys.argv[1])
bootloader, entries, library = read_archive(exe)
pe = struct.unpack_from('<I', bootloader, 0x3c)[0]
assert bootloader[pe:pe+4] == b'PE\0\0'
assert struct.unpack_from('<H', bootloader, pe+4)[0] == 0x8664
assert library == 'python313.dll'
contents = {name: data for name, _, data in entries}
source = Path(__file__).parent
files=('interface.html', 'credentials.py', 'page.py', 'chapters.py', 'projects.py', 'writer_chat.py', 'providers.py', 'exports.py', 'icon.ico')
for name in files:
    assert contents[name] == (render(source) if name == 'interface.html' else (source/name).read_bytes()), name
desktop = "desktop" in contents
entry = "desktop" if desktop else "novel"
assert [name for name, kind, _ in entries if kind == b"s"] == [entry]
assert marshal.loads(contents[entry]) == compile((source/f"{entry}.py").read_bytes(), f"{entry}.py", "exec")
if desktop:
    assert struct.unpack_from("<H", bootloader, pe + 24 + 68)[0] == 2, "Expected Windows GUI"
    assert contents["novel.py"] == (source/"novel.py").read_bytes()
    assert hashlib.sha256(contents["WebView2Loader.dll"]).hexdigest() == "462b36fd1be6ca9f7563466a89e57c41ef4a4def3e0a84fa885d203aea4a3aaf"
    for dll in ("WebView2Loader.dll", "WorkshopWindow.dll"):
        image = contents[dll]
        header = struct.unpack_from("<I", image, 60)[0]
        assert image[header:header+6] == b"PE\0\0\x64\x86"
        assert struct.unpack_from("<H", image, header + 22)[0] & 0x2000
    assert b"RunWorkshop\0" in contents["WorkshopWindow.dll"]
    assert b"CreateCoreWebView2EnvironmentWithOptions\0" in contents["WorkshopWindow.dll"]
    assert b"function desktopCloseState()" in contents["interface.html"]
    assert "desktopCloseState()".encode("utf-16-le") in contents["WorkshopWindow.dll"]
    for function in (b"GetWindowPlacement", b"SetWindowPlacement", b"GetMonitorInfoW"):
        assert function + b"\0" in contents["WorkshopWindow.dll"]
    print("PASS: Windows GUI, desktop entry, x64 host and Microsoft WebView2 loader.")
# Inspect the independently-addressable PE resource tree and compare every icon
# image with the source ICO, instead of only testing the appended Python bundle.
optional=pe+24
section_table=optional+struct.unpack_from('<H',bootloader,pe+20)[0]
n=struct.unpack_from('<H',bootloader,pe+6)[0]
sections=[struct.unpack_from('<8sIIIIIIHHI',bootloader,section_table+i*40) for i in range(n)]
assert all(s[4]+s[3] <= len(bootloader) for s in sections)
resource_rva,resource_size=struct.unpack_from('<II',bootloader,optional+128)
def file_offset(rva):
    for s in sections:
        if s[2] <= rva < s[2]+max(s[1],s[3]):return s[4]+rva-s[2]
    raise AssertionError('unmapped resource RVA')
base=file_offset(resource_rva)
def resources(offset=0):
    named,ids=struct.unpack_from('<HH',bootloader,base+offset+12)
    assert named == 0
    result={}
    for i in range(ids):
        key,target=struct.unpack_from('<II',bootloader,base+offset+16+8*i)
        if target & 0x80000000: result[key]=resources(target & 0x7fffffff)
        else:
            address,size,codepage,reserved=struct.unpack_from('<IIII',bootloader,base+target)
            assert resource_rva <= address < resource_rva+resource_size
            start=file_offset(address);result[key]=bootloader[start:start+size]
    return result
res=resources()
ico=contents['icon.ico'];count=struct.unpack_from('<H',ico,4)[0]
if desktop:
    assert 24 in res, "Missing Windows application manifest for COMCTL32 ordinal 380"
    manifest = res[24][1][0]
    assert manifest == (source / "desktop.manifest").read_bytes()
    root = ElementTree.fromstring(manifest)
    namespace = {"asm": "urn:schemas-microsoft-com:asm.v1"}
    assert root.tag == "{urn:schemas-microsoft-com:asm.v1}assembly"
    controls = root.find("asm:dependency/asm:dependentAssembly/asm:assemblyIdentity"
                         "[@name='Microsoft.Windows.Common-Controls']", namespace)
    assert controls is not None and controls.attrib == {
        "type": "win32", "name": "Microsoft.Windows.Common-Controls", "version": "6.0.0.0",
        "processorArchitecture": "*", "publicKeyToken": "6595b64144ccf1df", "language": "*",
    }, "Expected Windows Common Controls v6"
    print("PASS: Embedded startup manifest selects Windows Common Controls v6.")
assert set(res) == ({3, 14, 24} if desktop else {3, 14}) and len(res[3]) == count
for i in range(count):
    size,offset=struct.unpack_from('<II',ico,6+i*16+8)
    assert res[3][i+1][0] == ico[offset:offset+size]
assert struct.unpack_from('<HHH',res[14][1][0])==(0,1,count)
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    for name in files:(root/name).write_bytes(contents[name])
    sys.path.insert(0, str(root))
    namespace = {'__name__':'packaged_novel','__file__':str(root/'novel.py')}
    code = compile(contents["novel.py"], "novel.py", "exec") if desktop else marshal.loads(contents["novel"])
    exec(code, namespace)
    app = namespace['Workshop'](root/'data')
    assert app.state('main')['build_version'] == '2026.12.07.2'
    assert len(app.projects.entries())==1 and not app.state('main')['chapters']
    app.action("main", "ai-features", {"features": {"writer":"write", "review":True, "comment":False}})
    app.action('main','card',{'number':1,'title':'真实项目','goal':'','tags':'','refs':'','pacing':'先慢后快'})
    def mock_model(profile,role,instructions,payload,schema):
        if role=='writer':return {'body':'修订正文。' if payload['previous_draft'] else '首次正文。'}
        return {'issues':[],'notes':'','logic':'逻辑完整','ai_style':'语言自然','pacing':'节奏平稳'}
    namespace['call_model']=mock_model
    generated=app.action('main','generate',{'number':1})
    revised=app.action('main','revise',{'number':1,'version':generated['version'],'instruction':'修订'})
    app.action('main','review',{'number':1,'version':revised['version']})
    app.action('main','approve',{'number':1,'version':revised['version']})
    assert app.state('main')['can_comment']
    app.action('main','rename-project',{'name':'打包检查'})
    saved=app.action('main','save-project',{})
    assert Path(saved['path']).name=='打包检查.novelproj'
    app.action('main','autosave',{})
    assert len(list((root/'data').glob('*_自动保存.novelproj')))==1
    from exports import export_document
    output,_=export_document('打包检查',[{'number':1,'title':'章','body':'中文正文'}],'docx')
    assert ZipFile(io.BytesIO(output)).testzip() is None
    assert 'DEMO_SOURCE' not in namespace
print('PASS: PE AMD64 and icon resource tree; Python 3.13 runtime; exact packaged source/bytecode; generation, revision, review, finalization, rename, save, autosave and DOCX smoke test. Model output mocked; native Windows execution not tested.')
print('SHA256:',hashlib.sha256(exe.read_bytes()).hexdigest())
