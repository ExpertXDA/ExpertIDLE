"""Reproduce the selected artwork exactly; no redraw and no font embedding."""
from pathlib import Path
import hashlib, json, struct, base64
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
SIZES=(16,20,24,32,40,48,64,128,256)
def main():
    assets=ROOT/'assets'; source=assets/'approved-icon.png'
    image=Image.open(source).convert('RGBA')
    pngs=[]
    for size in (*SIZES,512):
        path=assets/f'ExpertIDLE-{size}.png'
        image.resize((size,size),Image.Resampling.LANCZOS).save(path)
        if size in SIZES:pngs.append(path.read_bytes())
    ico=struct.pack('<HHH',0,1,len(SIZES));offset=6+16*len(SIZES)
    for size,data in zip(SIZES,pngs):
        ico+=struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(data),offset);offset+=len(data)
    (assets/'ExpertIDLE.ico').write_bytes(ico+b''.join(pngs))
    # Legacy SVG consumers get the SAME artwork. This is an image wrapper,
    # explicitly not a claimed vector recreation of the selected image.
    data=base64.b64encode((assets/'ExpertIDLE-512.png').read_bytes()).decode('ascii')
    (assets/'expertidle.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 256 256"><title>ExpertIDLE · axolotl / аксолотль · approved raster artwork</title><image width="256" height="256" xlink:href="data:image/png;base64,'+data+'"/></svg>', encoding='utf-8')
    files=[source,assets/'ExpertIDLE.ico',*(assets/f'ExpertIDLE-{s}.png' for s in (*SIZES,512))]
    info={'source':'approved-icon.png','source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'method':'Exact supplied artwork, only LANCZOS downsampling; original file unchanged','sizes':list(SIZES),'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    (assets/'BRAND-MANIFEST.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(info,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
