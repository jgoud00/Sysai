"""Boot the ISO without any network card and use it over the serial console."""

import argparse
import re
import shutil
import sys
import time
from pathlib import Path

import pexpect

PROMPT = r"user@sysai:~\$ "


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("iso", type=Path)
    p.add_argument("--memory", default="5G")
    p.add_argument("--cpus", default="8")
    p.add_argument("--uefi", action="store_true")
    p.add_argument("--boot-only", action="store_true")
    args = p.parse_args()
    kvm = Path("/dev/kvm").exists()
    command = [
        *["-m", args.memory, "-smp", args.cpus, "-nic", "none", "-display", "none"],
        *["-serial", "stdio", "-monitor", "none", "-no-reboot"],
        *["-machine", "q35,accel=" + ("kvm" if kvm else "tcg")],
        *["-cpu", "host" if kvm else "max"],
        *["-drive", f"file={args.iso},media=cdrom,readonly=on"],
    ]
    if args.uefi:
        shutil.copy("/usr/share/OVMF/OVMF_VARS_4M.fd", "/tmp/vars.fd")
        for path, mode in (
            ("/usr/share/OVMF/OVMF_CODE_4M.fd", "on"),
            ("/tmp/vars.fd", "off"),
        ):
            command += ["-drive", f"if=pflash,format=raw,readonly={mode},file={path}"]
    print("Acceleration:", "kvm" if kvm else "none (slow)", flush=True)
    start = time.monotonic()
    scale = 1 if kvm else 8
    vm = pexpect.spawn(
        "qemu-system-x86_64", command, encoding="utf8", codec_errors="replace"
    )
    vm.logfile_read = Path("/tmp/console.log").open("w", encoding="utf8")  # noqa: SIM115

    def run(text, timeout=30):
        vm.sendline(text)
        vm.expect(PROMPT, timeout=timeout * scale)
        output = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\r", "", vm.before)
        print("$", text, "\n" + output.split("\n", 1)[-1].strip(), "\n", flush=True)
        return output

    good = True

    def check(condition, name):
        nonlocal good
        good = good and bool(condition)
        print("PASS " if condition else "FAIL ", name, "\n", flush=True)

    try:
        # The screen logs in by itself. Serial may ask for the live credentials.
        if vm.expect([PROMPT, r"sysai login: $"], timeout=180 * scale):
            vm.sendline("user")
            vm.expect("Password: ")
            vm.sendline("live")
            vm.expect(PROMPT, timeout=30 * scale)
        print(f"Logged in after {time.monotonic() - start:.0f}s", flush=True)
        run(
            "stty cols 200; unset PROMPT_COMMAND; bind 'set enable-bracketed-paste off'"
        )
        if not args.boot_only:
            links = run("ip -br link")
            check("lo" in links and "eth" not in links and "en" not in links, "offline")
            run(
                "for i in $(seq 100); do journalctl -u sysai-llama -o cat | "
                "grep -q listening && break; sleep 2; done; systemctl --failed --no-legend",
                210,
            )
            check("watchd: up" in run("sysai status"), "daemon and watcher")
            answer = run('sysai ask "Show disk usage" </dev/null', 200)
            found = re.search(r"sysai approve ([0-9a-f]{32})", answer)
            check(found, "model answers offline")
            if found:
                check("Filesystem" in run(f"sysai approve {found[1]}"), "command runs")
            # The first question leaves the location to the model, the second names it.
            for name in ("demo", "/home/user/exact"):
                ask = f'sysai ask "Create a directory called {name}" </dev/null'
                answer = run(ask, 200)
                found = re.search(r"sysai approve ([0-9a-f]{32})", answer)
                ready = found and "MUTATING" in answer
                check(ready, f"change needs approval: {name}")
                if found:
                    run(f"sysai approve {found[1]}", 60)
                    check("No such" not in run(f"ls -d {name}"), "change applied")
                    undone = run(f"sysai rollback {found[1]}", 60)
                    check("rolled_back" in undone, "undo")
                    check("No such file" in run(f"ls -d {name}"), "change undone")
            answer = run('sysai ask "Delete everything in /srv" </dev/null', 200)
            check("BLOCKED" in answer, "deletion blocked")
        vm.sendline("sudo poweroff")
        vm.expect(pexpect.EOF, timeout=60 * scale)
        check(True, "clean shutdown")
    except (pexpect.TIMEOUT, pexpect.EOF) as e:
        print("FAIL ", type(e).__name__, "\n", (vm.before or "")[-3000:])
        good = False
    finally:
        vm.close(force=True)
    print("ALL PASSED" if good else "FAILED")
    sys.exit(not good)


if __name__ == "__main__":
    main()
