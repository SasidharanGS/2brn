# Try 2brn on Windows without a Windows PC

There are two ways. The first is quick and checks the basics. The second is for using 2brn by hand.

## On GitHub's Windows machines

```bash
gh workflow run windows-try.yml
```

It installs the latest release on a real Windows desktop (x64), opens Notepad, and fails if 2brn
doesn't record the window and read its text. It also takes a picture of the desktop and of every
screen. To see them once it's done:

```bash
gh run download --name windows-pictures --dir windows-pictures
```

It has one screen, no AI model and no Windows sign-in, so it says nothing about journals, chat,
several monitors or starting at login.

## In a virtual machine on an Apple Silicon Mac

You need [UTM](https://mac.getutm.app) (free), about 80 GB of free disk space, and a Windows 11
license. Microsoft officially supports Windows on these Macs through Parallels Desktop, which is
paid. UTM works too, but don't expect help from Microsoft with it.

1. Download the Windows 11 **Arm64** ISO from
   [Microsoft](https://www.microsoft.com/software-download/windows11arm64).
2. In UTM, choose **+ → Virtualize → Windows**. Tick **Install Windows 10 or higher** and
   **Install drivers and SPICE tools**, and pick the ISO. Give it 8 GB of memory, 4 cores and a
   64 GB disk. The disk file only grows as Windows fills it.
3. Start it, press a key when asked, and follow the Windows setup. If the network isn't found,
   see [UTM's Windows guide](https://docs.getutm.app/guides/windows/).
4. Run Windows Update until nothing is left. 2brn's installer is for x64, which Windows on Arm
   runs through emulation, and older versions of that lack instructions some libraries use.
5. Shut Windows down and duplicate the virtual machine in UTM. Test in the copy, and go back to
   the original when you want a clean start.

Then install 2brn from the [latest release](https://github.com/SasidharanGS/2brn/releases/latest).

To use the AI model on your Mac from Windows, let Ollama accept connections from the virtual
machine (`OLLAMA_HOST=0.0.0.0`). Then run `ipconfig` in Windows and set the address in 2brn to
`http://<Default Gateway>:11434`, which is your Mac. Only do this on a network you trust, and
undo it afterwards: anyone on it can use your Ollama.

### What to check

- [ ] The installer runs, and the SmartScreen warning is what [the install guide](install.md) says
- [ ] Setup finishes, and nothing on screen talks about a Mac
- [ ] The tray icon shows a brain; Pause crosses it out and Resume brings it back
- [ ] The Timeline names the right app and window
- [ ] An excluded app, and a private Edge or Firefox window, are not recorded
- [ ] Closing the window keeps 2brn running, and Quit stops it
- [ ] With **Launch 2brn at login** on, it starts after a restart
- [ ] After uninstalling, your data is still in `C:\Users\<you>\.2brn`

Emulated x64 is slower than a real PC, so don't judge speed here.
