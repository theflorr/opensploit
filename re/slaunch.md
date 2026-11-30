# SLaunch.exe - reversing notes

`SLaunch.exe` (395,776 bytes, PE32+ x64, image base `0x140000000`, PDB leak
`C:\Users\quivi\source\repos\SLaunch\x64\Release\SLaunch.pdb`).

## What it is

**Not an injector.** It is a *version-pinning Roblox launcher*. It makes sure the
machine is running the Roblox build that Solara's core supports, registers
itself as the `roblox-player:` protocol handler, and starts the player with a
job object.

Verified by import table + disassembly: **no** `VirtualAllocEx`,
**no** `WriteProcessMemory`, **no** `QueueUserAPC`, **no** `CreateRemoteThread`,
**no** driver or device IO. Only process creation/management.

## Imports that matter

```
KERNEL32  CreateProcessW  ResumeThread  OpenProcess  TerminateProcess
          CreateJobObjectW  SetInformationJobObject  AssignProcessToJobObject
          WaitForSingleObject  GetExitCodeProcess  CreateToolhelp32Snapshot
          Process32FirstW/NextW  QueryFullProcessImageNameW  CommandLineToArgvW
          GetFileAttributesExW  MoveFileExW  SetFileInformationByHandle
WINHTTP   WinHttpOpen/Connect/OpenRequest/SendRequest/ReceiveResponse/ReadData...
BCRYPT    BCryptOpenAlgorithmProvider/CreateHash/HashData/FinishHash  (SHA-256)
WINTRUST  WinVerifyTrust  WTHelperGetProvSignerFromChain  (Authenticode)
ADVAPI32  registry access
SHELL32   CommandLineToArgvW (delay)
```

## Strings that define the behaviour

```
RobloxPlayer.exe
robloxplayerinstaller
roblox-player:
https://clientsettingscdn.roblox.com/v2/client-version/WindowsPlayer
https://setup.rbxcdn.com/channel/common/
SOFTWARE\ROBLOX Corporation\Environments\RobloxPlayer\Channel
Software\Classes\roblox-player\shell\open\command
Software\SLaunch
No verified LIVE player is installed, and the installer could not be downloaded
or completed. The protocol registration was not changed.
Could not find a verified LIVE player to launch. Check the network and installation.
The LIVE player is available, but SLaunch could not save the LIVE channel for this user.
The LIVE player is available, but SLaunch could not register the roblox-player protocol.
The Roblox player could not be started.
```

## Launch routine (function at `0x140009a70`)

Reverse read of the call site (`0x140009c58`):

```
CreateProcessW(
    lpApplicationName = <player exe path>,   // std::wstring arg
    lpCommandLine     = <built command line>,// built by sub_140009130
    lpProcessAttributes = NULL,
    lpThreadAttributes  = NULL,
    bInheritHandles     = FALSE,
    dwCreationFlags     = 0x4,               // CREATE_SUSPENDED
    lpEnvironment       = NULL,
    lpCurrentDirectory  = <cwd>,
    lpStartupInfo       = &si,               // cb = 0x68
    lpProcessInformation= &pi
)
```

Before that, `0x140009ab6` → `CreateJobObjectW(NULL, NULL)`, then two
`SetInformationJobObject` calls:

| class | struct | value |
|---|---|---|
| 7 `JobObjectBasicUIRestrictions` | 16 bytes | |
| 9 `JobObjectExtendedLimitInformation` | 0x90 bytes | `LimitFlags = 0x800` (`JOB_OBJECT_LIMIT_BREAKAWAY_OK`) |

After a successful create:

```
AssignProcessToJobObject(job, hProcess)    // only if the job was set up
ResumeThread(hThread)
```

and later `WaitForSingleObject` / `GetExitCodeProcess` / `TerminateProcess`
(it babysits the child).

## Overall flow

1. Query `clientsettingscdn.roblox.com` for the LIVE WindowsPlayer version.
2. Download the deployment manifest/files from `setup.rbxcdn.com/channel/common/`.
3. Verify each file's Authenticode signature (`WinVerifyTrust`) and SHA-256
   (`BCrypt*`).
4. Write the Roblox channel under
   `HKCU\SOFTWARE\ROBLOX Corporation\Environments\RobloxPlayer\Channel` so the
   official launcher serves the pinned build.
5. Register `HKCU\Software\Classes\roblox-player\shell\open\command` → SLaunch.
6. Launch the verified `RobloxPlayer.exe` suspended, put it in a job object,
   resume it, and babysit it.

## Consequence for OpenSploit

SLaunch does **not** perform or enable the injection itself. It only guarantees
the client binary that the core was built against is the one running.

The core's own injection is APC-based (`QueueUserAPC`, resolved dynamically;
`OpenProcess` + `VirtualAllocEx` + `WriteProcessMemory` are static imports), and
the injected module connects back to the core over loopback. That means the
**core must be listening before / while the client comes up** - booting it after
the game is already running leaves no module to talk to, and `/execute_script`
answers `200` while dropping the script.

Practical rules for our host:

- start the core at app launch, keep it alive;
- launch Roblox (ideally the pinned build) with the core already up;
- only report success when the client has an established loopback channel to the
  core (`established_pids()` in `bridge.py`).
