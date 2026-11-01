// Scoped native input transport for the opt-in desktop UAT. Never runs in offline tests.
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class BootstrapUatInput {
    [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT {
        public int x,y; public uint data,flags,time; public UIntPtr extra;
    }
    [StructLayout(LayoutKind.Sequential)] struct KEYBDINPUT {
        public ushort vk,scan; public uint flags,time; public UIntPtr extra;
    }
    [StructLayout(LayoutKind.Explicit)] struct UNION {
        [FieldOffset(0)] public MOUSEINPUT mouse; [FieldOffset(0)] public KEYBDINPUT key;
    }
    [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint type; public UNION data; }
    [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint n, INPUT[] input, int size);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int mode);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint key, uint mapType);
    [DllImport("user32.dll")] public static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    public static IntPtr Target; public static uint Owner;
    public static void Guard() {
        uint owner; GetWindowThreadProcessId(Target, out owner);
        if (Target == IntPtr.Zero || GetForegroundWindow()!=Target || owner!=Owner)
            throw new InvalidOperationException("UAT window lost focus/ownership; no input sent");
        foreach (int key in new[]{0x10,0x11,0x12,0x5B,0x5C})
            if ((GetAsyncKeyState(key)&0x8000)!=0)
                throw new InvalidOperationException("Release physical modifier keys before UAT input");
    }
    static INPUT Key(int vk, int scan, uint flags) {
        return new INPUT { type=1, data=new UNION { key=new KEYBDINPUT {
            vk=(ushort)vk, scan=(ushort)(vk==0 ? scan : (int)MapVirtualKey((uint)vk,0)), flags=flags } } };
    }
    static void Send(List<INPUT> events) {
        Guard();
        if (SendInput((uint)events.Count, events.ToArray(), Marshal.SizeOf<INPUT>())!=events.Count)
            throw new InvalidOperationException("SendInput incomplete/blocked; no success inferred");
    }
    public static void Chord(int[] keys) {
        var input=new List<INPUT>();
        foreach (int key in keys) input.Add(Key(key,0,(key>=0x21 && key<=0x28)?1u:0u));
        for(int i=keys.Length-1;i>=0;i--) input.Add(Key(keys[i],0,2u|((keys[i]>=0x21 && keys[i]<=0x28)?1u:0u)));
        Guard();
        uint sent=SendInput((uint)input.Count,input.ToArray(),Marshal.SizeOf<INPUT>());
        if (sent!=input.Count) {
            // Release only after attempted partial injection, never on a failed Guard().
            var release=new List<INPUT>(); foreach(int key in keys) release.Add(Key(key,0,2));
            SendInput((uint)release.Count,release.ToArray(),Marshal.SizeOf<INPUT>());
            throw new InvalidOperationException("SendInput incomplete/blocked; no success inferred");
        }
    }
    public static void Text(string text) {
        var input=new List<INPUT>();
        foreach(char c in text) { input.Add(Key(0,c,4)); input.Add(Key(0,c,6)); }
        Send(input);
    }
}
