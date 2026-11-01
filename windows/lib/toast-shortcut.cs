using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace Bootstrap {
    // Shell links carry the desktop toast identity in their property store.
    public static class ToastShortcut {
        [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
        class ShellLink { }
        [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IShellLinkW {
            void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int size, IntPtr data, uint flags);
            void GetIDList(out IntPtr pidl);
            void SetIDList(IntPtr pidl);
            void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder text, int size);
            void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string text);
            void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int size);
            void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string path);
            void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder text, int size);
            void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string text);
            void GetHotkey(out short key);
            void SetHotkey(short key);
            void GetShowCmd(out int command);
            void SetShowCmd(int command);
            void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int size, out int index);
            void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string path, int index);
            void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, uint reserved);
            void Resolve(IntPtr window, uint flags);
            void SetPath([MarshalAs(UnmanagedType.LPWStr)] string path);
        }
        [StructLayout(LayoutKind.Sequential)]
        struct PropertyKey { public Guid format; public uint id; }
        [StructLayout(LayoutKind.Explicit, Size=24)]
        struct PropVariant {
            [FieldOffset(0)] public ushort type;
            [FieldOffset(8)] public IntPtr text;
        }
        [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IPropertyStore {
            void GetCount(out uint count);
            void GetAt(uint index, out PropertyKey key);
            void GetValue(ref PropertyKey key, out PropVariant value);
            void SetValue(ref PropertyKey key, ref PropVariant value);
            void Commit();
        }
        [DllImport("ole32.dll")]
        static extern int PropVariantClear(ref PropVariant value);
        static PropertyKey AppIdKey() {
            return new PropertyKey { format=new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), id=5 };
        }
        public static void Create(string path, string target, string arguments, string appId) {
            var link=(IShellLinkW)new ShellLink();
            var value=new PropVariant { type=31, text=Marshal.StringToCoTaskMemUni(appId) };
            try {
                link.SetPath(target);
                link.SetArguments(arguments);
                link.SetDescription("Bootstrap terminal agent notifications");
                link.SetShowCmd(7);
                var store=(IPropertyStore)link;
                var key=AppIdKey();
                store.SetValue(ref key, ref value);
                store.Commit();
                ((IPersistFile)link).Save(path, true);
            } finally {
                PropVariantClear(ref value);
                Marshal.FinalReleaseComObject(link);
            }
        }
        public static string GetAppId(string path) {
            var link=(IShellLinkW)new ShellLink();
            var value=new PropVariant();
            try {
                ((IPersistFile)link).Load(path, 0);
                var key=AppIdKey();
                ((IPropertyStore)link).GetValue(ref key, out value);
                return value.type==31 ? Marshal.PtrToStringUni(value.text) : null;
            } finally {
                PropVariantClear(ref value);
                Marshal.FinalReleaseComObject(link);
            }
        }
    }
}
