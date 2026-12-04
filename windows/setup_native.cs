using System;
using System.Runtime.InteropServices;
public static class ExpertIDLEDpi {
    [DllImport("user32.dll", SetLastError=true)] public static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll", SetLastError=true)] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern IntPtr GetWindowDpiAwarenessContext(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool AreDpiAwarenessContextsEqual(IntPtr a, IntPtr b);
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int id);
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr hwnd,int attr,ref int value,int size);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr hwnd,int attr,out int value,int size);
    [DllImport("dwmapi.dll")] public static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd,ref Margins margins);
    [StructLayout(LayoutKind.Sequential)] public struct Margins { public int left,right,top,bottom; }
    public static int Backdrop(IntPtr hwnd,int value) {
        int dark=1; DwmSetWindowAttribute(hwnd,20,ref dark,4);
        Margins m=new Margins(); m.left=m.right=m.top=m.bottom=(value==1?0:-1);
        int hr=DwmExtendFrameIntoClientArea(hwnd,ref m); if(hr<0)return hr;
        hr=DwmSetWindowAttribute(hwnd,38,ref value,4);
        if(hr<0) { m.left=m.right=m.top=m.bottom=0;DwmExtendFrameIntoClientArea(hwnd,ref m); }
        return hr;
    }
}
