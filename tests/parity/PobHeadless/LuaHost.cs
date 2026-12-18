using System.Runtime.InteropServices;

namespace PobHeadless;

// LuaJIT (lua51.dll from the evryBuild folder) through P/Invoke. Only the calls the runner needs.
internal sealed class LuaHost : IDisposable
{
    private const int GlobalsIndex = -10002;
    private const string Lib = "lua51";

    // Errors are returned as strings from EB_call so the traceback is produced inside the Lua state.
    private const string Prelude =
        "function EB_call(f) local ok, err = xpcall(f, debug.traceback) if ok then return nil end return tostring(err) end";

    private readonly IntPtr _state;

    private LuaHost(IntPtr state) => _state = state;

    public static LuaHost Open(string pobDirectory)
    {
        SetDllDirectory(pobDirectory);
        NativeLibrary.SetDllImportResolver(typeof(LuaHost).Assembly, (name, _, _) =>
            name == Lib ? NativeLibrary.Load(Path.Combine(pobDirectory, "lua51.dll")) : IntPtr.Zero);

        IntPtr state = luaL_newstate();
        if (state == IntPtr.Zero) throw new LuaException("luaL_newstate failed.");
        luaL_openlibs(state);
        var host = new LuaHost(state);
        host.Run(Prelude, "=prelude");
        return host;
    }

    public void SetGlobal(string name, string value)
    {
        lua_pushstring(_state, value);
        lua_setfield(_state, GlobalsIndex, name);
    }

    public void RunString(string code, string chunkName) => Run(code, chunkName);

    public void RunFile(string path)
    {
        lua_getfield(_state, GlobalsIndex, "EB_call");
        if (luaL_loadfile(_state, path) != 0) throw new LuaException(PopString());
        if (lua_pcall(_state, 1, 1, 0) != 0) throw new LuaException(PopString());
        string? error = ReadString(-1);
        lua_settop(_state, -2);
        if (error is not null) throw new LuaException($"{path}: {error}");
    }

    private void Run(string code, string chunkName)
    {
        if (luaL_loadbuffer(_state, code, (UIntPtr)(uint)System.Text.Encoding.UTF8.GetByteCount(code), chunkName) != 0)
            throw new LuaException(PopString());
        if (lua_pcall(_state, 0, 0, 0) != 0) throw new LuaException(PopString());
    }

    private string? ReadString(int index)
    {
        IntPtr p = lua_tolstring(_state, index, IntPtr.Zero);
        return p == IntPtr.Zero ? null : Marshal.PtrToStringUTF8(p);
    }

    private string PopString()
    {
        string message = ReadString(-1) ?? "(no Lua error message)";
        lua_settop(_state, -2);
        return message;
    }

    public void Dispose() => lua_close(_state);

    [DllImport("kernel32", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool SetDllDirectory(string path);

    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr luaL_newstate();
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern void luaL_openlibs(IntPtr l);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)]
    private static extern int luaL_loadfile(IntPtr l, [MarshalAs(UnmanagedType.LPUTF8Str)] string filename);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)]
    private static extern int luaL_loadbuffer(IntPtr l, [MarshalAs(UnmanagedType.LPUTF8Str)] string buffer, UIntPtr size,
        [MarshalAs(UnmanagedType.LPUTF8Str)] string name);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern int lua_pcall(IntPtr l, int nargs, int nresults, int errfunc);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern IntPtr lua_tolstring(IntPtr l, int index, IntPtr length);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern void lua_settop(IntPtr l, int index);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)]
    private static extern void lua_getfield(IntPtr l, int index, [MarshalAs(UnmanagedType.LPUTF8Str)] string key);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)]
    private static extern void lua_setfield(IntPtr l, int index, [MarshalAs(UnmanagedType.LPUTF8Str)] string key);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)]
    private static extern void lua_pushstring(IntPtr l, [MarshalAs(UnmanagedType.LPUTF8Str)] string value);
    [DllImport(Lib, CallingConvention = CallingConvention.Cdecl)] private static extern void lua_close(IntPtr l);
}

internal sealed class LuaException(string message) : Exception(message);
