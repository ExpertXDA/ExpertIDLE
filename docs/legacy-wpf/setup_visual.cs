// Owned WPF chrome, bounded window transitions and a local, read-only log viewer.
// No external editor, process injection, global theme changes or screen capture.
using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
using System.Windows.Interop;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shell;
using System.Windows.Threading;

// Whole-HWND alpha only during transitions. Ordinary material opacity remains 1.
// Temporary WS_EX_LAYERED is removed after opening so DWM material may resume.
public sealed class ExpertNativeFade : Animatable {
    [DllImport("user32.dll",EntryPoint="GetWindowLongPtrW",ExactSpelling=true,SetLastError=true)] static extern IntPtr GetWindowLongPtr(IntPtr h,int index);
    [DllImport("user32.dll",EntryPoint="SetWindowLongPtrW",ExactSpelling=true,SetLastError=true)] static extern IntPtr SetWindowLongPtr(IntPtr h,int index,IntPtr value);
    [DllImport("user32.dll",SetLastError=true)] static extern bool SetLayeredWindowAttributes(IntPtr h,uint key,byte alpha,uint flags);
    [DllImport("user32.dll")] static extern bool RedrawWindow(IntPtr h,IntPtr rect,IntPtr region,uint flags);
    const long Layered=0x00080000;
    IntPtr hwnd;bool ownsLayer;
    public bool Ready {get;private set;}
    public static readonly DependencyProperty LevelProperty=DependencyProperty.Register("Level",typeof(double),typeof(ExpertNativeFade),new PropertyMetadata(1.0,OnLevelValueChanged));
    public double Level {get{return (double)GetValue(LevelProperty);}set{SetValue(LevelProperty,value);}}
    static void OnLevelValueChanged(DependencyObject sender,DependencyPropertyChangedEventArgs e){var f=(ExpertNativeFade)sender;if(f.Ready)SetLayeredWindowAttributes(f.hwnd,0,(byte)Math.Round(255*Math.Max(0,Math.Min(1,(double)e.NewValue))),2);}
    protected override Freezable CreateInstanceCore(){return new ExpertNativeFade();}
    public bool Prepare(Window window,double initial){
        hwnd=new WindowInteropHelper(window).Handle;if(hwnd==IntPtr.Zero)return false;
        long style=GetWindowLongPtr(hwnd,-20).ToInt64();
        if((style&Layered)!=0&&!ownsLayer)return false; // Do not overwrite another alpha/color-key policy.
        if(!ownsLayer){SetWindowLongPtr(hwnd,-20,new IntPtr(style|Layered));ownsLayer=(GetWindowLongPtr(hwnd,-20).ToInt64()&Layered)!=0;}
        Ready=ownsLayer;
        if(Ready){Level=initial;Ready=SetLayeredWindowAttributes(hwnd,0,(byte)Math.Round(initial*255),2);}
        if(!Ready)Release();return Ready;
    }
    public void Release(){
        BeginAnimation(LevelProperty,null);
        if(hwnd!=IntPtr.Zero&&ownsLayer){SetLayeredWindowAttributes(hwnd,0,255,2);long now=GetWindowLongPtr(hwnd,-20).ToInt64();SetWindowLongPtr(hwnd,-20,new IntPtr(now&~Layered));RedrawWindow(hwnd,IntPtr.Zero,IntPtr.Zero,0x485);}
        ownsLayer=false;Ready=false;
    }
}

public sealed class ExpertWindowMotion {
    readonly Window window;
    readonly bool reduced;
    readonly DispatcherTimer deadline;
    bool finalClose, closing, opened;
    readonly ExpertNativeFade fadeTarget=new ExpertNativeFade();
    public event EventHandler OpenSettled;
    bool? modalResult;
    public bool CanClose { get; set; }
    public int OpenCount { get; private set; }
    public int CloseCount { get; private set; }
    public ExpertWindowMotion(Window target, bool reduceMotion) {
        window=target; reduced=reduceMotion; CanClose=true;
        // Entire owned window is invisible before it is mapped; never reveal a
        // generic native caption with an animated child over an opaque host.
        window.WindowStyle=WindowStyle.None;
        var chrome=new WindowChrome { CaptionHeight=42, ResizeBorderThickness=new Thickness(target.ResizeMode==ResizeMode.NoResize?0:5), GlassFrameThickness=new Thickness(0), CornerRadius=new CornerRadius(0), UseAeroCaptionButtons=false, NonClientFrameEdges=NonClientFrameEdges.None };
        WindowChrome.SetWindowChrome(window,chrome);
        window.SourceInitialized+=(s,e)=>{if(!reduced)fadeTarget.Prepare(window,0);};
        deadline=new DispatcherTimer(DispatcherPriority.Normal, window.Dispatcher);
        deadline.Interval=TimeSpan.FromMilliseconds(400);
        deadline.Tick+=(s,e)=>FinishClose();
        window.Loaded+=OnLoaded;
        window.Closing+=OnClosing;
        window.Closed+=(s,e)=>{ deadline.Stop(); fadeTarget.Release(); };
        Wire("ChromeClose",()=>window.Close());
        Wire("ChromeMinimize",()=>SystemCommands.MinimizeWindow(window));
        Wire("ChromeMaximize",()=> { if(window.WindowState==WindowState.Maximized)SystemCommands.RestoreWindow(window);else SystemCommands.MaximizeWindow(window); });
        var title=window.FindName("ChromeTitle") as TextBlock;
        if(title!=null)title.Text=window.Title;
        var icon=window.FindName("ChromeIcon") as Image;
        if(icon!=null)icon.Source=window.Icon;
        var caption=window.FindName("ChromeHeader") as FrameworkElement;
        if(caption!=null) {
            caption.MouseRightButtonUp+=(s,e)=>{ var p=window.PointToScreen(Mouse.GetPosition(window));SystemCommands.ShowSystemMenu(window,p);e.Handled=true; };
        }
    }
    void Wire(string name, Action action) {
        var button=window.FindName(name) as Button;
        if(button!=null) { WindowChrome.SetIsHitTestVisibleInChrome(button,true);button.Click+=(s,e)=>action(); }
    }
    void OnLoaded(object sender,RoutedEventArgs e) {
        if(opened)return;opened=true;OpenCount++;
        if(reduced||!fadeTarget.Ready) {fadeTarget.Release();if(OpenSettled!=null)OpenSettled(this,EventArgs.Empty);return;}
        var fade=new DoubleAnimation(0,1,TimeSpan.FromMilliseconds(240)){EasingFunction=new CubicEase{EasingMode=EasingMode.EaseOut},FillBehavior=FillBehavior.Stop};
        fade.FillBehavior=FillBehavior.HoldEnd;
        fade.Completed+=(s,a)=>{fadeTarget.Release();if(OpenSettled!=null)OpenSettled(this,EventArgs.Empty);};
        fadeTarget.BeginAnimation(ExpertNativeFade.LevelProperty,fade,HandoffBehavior.SnapshotAndReplace);
    }
    void OnClosing(object sender,System.ComponentModel.CancelEventArgs e) {
        if(!CanClose) {e.Cancel=true;return;}
        if(finalClose||reduced)return;
        e.Cancel=true;
        if(closing)return;
        closing=true;CloseCount++;modalResult=window.DialogResult;
        window.IsHitTestVisible=false;
        if(!fadeTarget.Prepare(window,1)){finalClose=true;e.Cancel=false;return;}
        var fade=new DoubleAnimation(1,0,TimeSpan.FromMilliseconds(160)){EasingFunction=new CubicEase{EasingMode=EasingMode.EaseIn},FillBehavior=FillBehavior.HoldEnd};
        fade.Completed+=(s,a)=>FinishClose();deadline.Start();
        fadeTarget.BeginAnimation(ExpertNativeFade.LevelProperty,fade,HandoffBehavior.SnapshotAndReplace);
    }
    void FinishClose() {
        if(finalClose||!closing)return;deadline.Stop();
        // Re-check the busy guard rather than killing an installer worker.
        if(!CanClose) { closing=false;fadeTarget.Release();window.IsHitTestVisible=true;return; }
        finalClose=true;
        if(modalResult.HasValue) {try{window.DialogResult=modalResult;}catch(InvalidOperationException){window.Close();}}
        else window.Close();
    }
    public static ExpertWindowMotion Attach(Window window,bool reduced) {return new ExpertWindowMotion(window,reduced);}
}

public sealed class ExpertLogReader : IDisposable {
    const int Limit=256*1024;
    readonly string path;
    readonly TextBox text;
    readonly TextBlock status;
    readonly DispatcherTimer timer;
    DateTime lastWrite=DateTime.MinValue;
    long lastSize=-1;
    public bool Paused {get;set;}
    public string LastText { get { return text.Text; } }
    public ExpertLogReader(Window owner,TextBox output,TextBlock label,string file) {
        text=output;status=label;path=file;
        timer=new DispatcherTimer(DispatcherPriority.Background,owner.Dispatcher);
        timer.Interval=TimeSpan.FromMilliseconds(750);timer.Tick+=(s,e)=>Refresh(false);
        owner.Closed+=(s,e)=>Dispose();
        Refresh(true);timer.Start();
    }
    public void Refresh(bool force) {
        if(Paused&&!force)return;
        // Respect a user's active selection/copy and manual scroll position.
        if(text.SelectionLength>0&&!force)return;
        try {
            var info=new FileInfo(path);
            if(!info.Exists){status.Text="Журнал ещё не создан. Записи появятся здесь после начала установки.";return;}
            if(!force&&info.LastWriteTimeUtc==lastWrite&&info.Length==lastSize)return;
            long size=info.Length;bool follow=text.VerticalOffset>=text.ExtentHeight-text.ViewportHeight-4;
            int selection=text.SelectionStart;double offset=text.VerticalOffset;
            byte[] bytes;
            using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)) {
                long start=Math.Max(0,stream.Length-Limit);stream.Seek(start,SeekOrigin.Begin);
                int capacity=(int)Math.Min(Limit,stream.Length-start);bytes=new byte[capacity];int n=0,read;
                while(n<capacity&&(read=stream.Read(bytes,n,capacity-n))>0)n+=read;
                if(n!=capacity)Array.Resize(ref bytes,n);
            }
            string content=Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF');
            if(size>Limit) {int first=content.IndexOf('\n');if(first>=0)content=content.Substring(first+1);content="[Показан конец журнала, не более 256 КиБ]\r\n"+content;}
            text.Text=content;
            text.Select(Math.Min(selection,content.Length),0);
            if(follow)text.ScrollToEnd();else text.ScrollToVerticalOffset(offset);
            status.Text="Обновлено "+DateTime.Now.ToString("HH:mm:ss")+" · Только чтение · UTF-8";
            lastWrite=info.LastWriteTimeUtc;lastSize=size;
        }catch(IOException){status.Text="Журнал занят. Следующая попытка чтения выполнится автоматически.";}
         catch(UnauthorizedAccessException){status.Text="Нет доступа к журналу установки.";}
    }
    public void FindNext(string needle) {
        if(String.IsNullOrEmpty(needle))return;
        int start=text.SelectionStart+text.SelectionLength;
        int at=text.Text.IndexOf(needle,Math.Min(start,text.Text.Length),StringComparison.OrdinalIgnoreCase);
        if(at<0)at=text.Text.IndexOf(needle,StringComparison.OrdinalIgnoreCase);
        if(at>=0){text.Focus();text.Select(at,needle.Length);text.ScrollToLine(text.GetLineIndexFromCharacterIndex(at));}
        else status.Text="Совпадений не найдено.";
    }
    public void Copy() {try{Clipboard.SetText(text.SelectionLength>0?text.SelectedText:text.Text);}catch(System.Runtime.InteropServices.COMException){status.Text="Буфер обмена занят. Повторите копирование.";}}
    public void SaveCopy(Window owner) {
        var dialog=new Microsoft.Win32.SaveFileDialog{FileName="ExpertIDLE-install.log",Filter="Журнал (*.log)|*.log|Текст (*.txt)|*.txt",OverwritePrompt=true};
        if(dialog.ShowDialog(owner)!=true)return;
        try{File.WriteAllText(dialog.FileName,text.Text,new UTF8Encoding(false));status.Text="Копия сохранена.";}
        catch(Exception ex){if(!(ex is IOException)&&!(ex is UnauthorizedAccessException))throw;status.Text="Не удалось сохранить копию: "+ex.Message;}
    }
    public void Dispose(){timer.Stop();}
}
