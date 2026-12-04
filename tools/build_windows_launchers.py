"""Cross-build first-party PE hosts; this is NOT a native Windows test."""
from pathlib import Path
import struct,subprocess,sys,shutil
ROOT=Path(__file__).resolve().parents[1]

def entry(kind,ident,data):
    header=struct.pack('<IIHHHHIHHII',len(data),32,0xffff,kind,0xffff,ident,0,0x1030,0x409,0,0)
    return header+data+b'\0'*((-len(data))%4)

def libraries(build,exports):
    from tools.native_toolchain import import_library
    libs=[]
    for dll,symbols in exports.items():
        definition=build/(dll+'.def');definition.write_text('LIBRARY '+dll+'.dll\nEXPORTS\n'+'\n'.join(' '+s for s in symbols)+'\n')
        lib=build/(dll+'.lib')
        import_library(definition,lib);libs.append(str(lib))
    return libs

def main():
    sys.path.insert(0,str(ROOT))
    from tools.build_brand_assets import main as assets
    from tools.build_native_setup import build as native_build,icon_resources,EXPORTS
    from tools.version_resource import version_info
    from expertidle import __version__
    from tools.native_toolchain import compile_c,link_executable
    assets();native_build()
    folder=ROOT/'windows/build';folder.mkdir(exist_ok=True)
    exports={key:list(value) for key,value in EXPORTS.items() if key in ('kernel32','shell32','user32')}
    exports['kernel32'].append('SetCurrentDirectoryW')
    libs=libraries(folder,exports)
    name='ExpertIDLE.exe';obj=folder/'launcher.obj';dest=ROOT/'windows'/name
    (folder/'app.res').write_bytes(icon_resources()+entry(16,1,version_info(__version__,name,'ExpertIDLE')))
    compile_c(ROOT/'windows/launcher.c',obj)
    link_executable(dest,[obj,*libs,folder/'app.res'])
    # Local recovery launcher is the same precompiled GUI. No runtime csc path.
    shutil.copyfile(ROOT/'windows/ExpertIDLE.SetupHost.exe',ROOT/'ExpertIDLE-Setup.exe')
    print(dest)
if __name__=='__main__':main()
