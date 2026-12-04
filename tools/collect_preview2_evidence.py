"""Collect six real capture reports and encode their timed application frames."""
from pathlib import Path
import json,subprocess,statistics
ROOT=Path(__file__).resolve().parents[1]
V=ROOT/'verification/installer-ui'

def main():
    reports=[json.loads((V/f'dpi-{s}'/'report.json').read_text()) for s in ('1','1.25','1.5','1.75','2','2.5')]
    assert all(r['status']=='CAPTURED' and not r['errors'] and len(r['shots'])==11 for r in reports)
    summary={'status':'CAPTURED','scales':[r['scale'] for r in reports],'images':sum(len(r['shots']) for r in reports),
        'cases_per_scale':11,'reports':[f'dpi-{s}/report.json' for s in ('1','1.25','1.5','1.75','2','2.5')],
        'windows_wpf_dwm':'NOT_RUN','frames_are_real_Qt':True,'computer_use':False}
    (V/'visual-suite.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    frames=reports[0]['frames'];assert len(frames)>20
    durations=[b['timestamp']-a['timestamp'] for a,b in zip(frames,frames[1:])]+[.15]
    concat=V/'frames.txt';concat.write_text(''.join(f"file '{Path(f['file']).as_posix()}'\nduration {d:.6f}\n" for f,d in zip(frames,durations))+f"file '{frames[-1]['file']}'\n")
    output=ROOT.parent/'ExpertIDLE-0.4.0-preview.2-motion.mp4'
    subprocess.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(concat),'-fps_mode','vfr','-c:v','libx264','-preset','veryfast','-crf','22','-pix_fmt','yuv420p','-movflags','+faststart',str(output)],check=True)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(output)]))
    summary['video']={'frames':len(frames),'timestamp_seconds':sum(durations),'mp4_seconds':probe['format']['duration'],
                      'capture_median_ms':statistics.median(durations[:-1])*1000,
                      'capture_p95_ms':sorted(durations[:-1])[int(.95*(len(durations)-2))]*1000,
                      'presented_fps':'NOT_MEASURED','note':'True app-only captures. Final frame repeated for container duration; no Windows/DWM.'}
    (V/'evidence-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
