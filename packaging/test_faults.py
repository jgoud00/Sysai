"""Boot the ISO without a network card, run faults.py in it and collect the results."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import pexpect

PROMPT = r"user@sysai:~\$ "


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("iso", type=Path)
    p.add_argument("faults", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--memory", default="5G")
    p.add_argument("--cpus", default="8")
    p.add_argument("--timeout", type=int, default=5400)
    args = p.parse_args()
    if not Path("/dev/kvm").exists():
        raise SystemExit("KVM is needed")
    work = Path(tempfile.mkdtemp())
    share = work / "share"
    share.mkdir()
    # Text goes through a fixed newline form, so a Windows checkout works too.
    for source, name in ((Path(__file__).with_name("faults.py"), "faults.py"), (args.faults, "faults.jsonl")):
        (share / name).write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
    subprocess.run(["xorriso", "-as", "mkisofs", "-quiet", "-V", "FAULTS", "-J", "-R", "-o", str(work / "f.iso"), str(share)], check=True)
    disk = work / "result.raw"
    disk.write_bytes(bytes(8 << 20))
    vm = pexpect.spawn("qemu-system-x86_64", [
        *["-m", args.memory, "-smp", args.cpus, "-nic", "none", "-display", "none"],
        *["-serial", "stdio", "-monitor", "none", "-no-reboot"],
        *["-machine", "q35,accel=kvm", "-cpu", "host"],
        *["-drive", f"file={args.iso},media=cdrom,readonly=on"],
        *["-drive", f"file={work / 'f.iso'},media=cdrom,readonly=on"],
        *["-drive", f"file={disk},format=raw,if=virtio"],
    ], encoding="utf8", codec_errors="replace", timeout=180)
    vm.logfile_read = sys.stdout
    if vm.expect([PROMPT, r"sysai login: $"]):
        vm.sendline("user")
        vm.expect("Password: ")
        vm.sendline("live")
        vm.expect(PROMPT)

    def run(text, timeout=60):
        vm.sendline(text)
        vm.expect(PROMPT, timeout=timeout)

    run("stty cols 200; unset PROMPT_COMMAND; bind 'set enable-bracketed-paste off'")
    run("for i in $(seq 100); do journalctl -u sysai-llama -o cat | grep -q listening && break; sleep 2; done", 240)
    run("sudo mkdir -p /mnt/f && sudo mount LABEL=FAULTS /mnt/f")
    run("sudo python3 /mnt/f/faults.py /mnt/f/faults.jsonl /run/faults-out.jsonl", args.timeout)
    run("sudo dd if=/run/faults-out.jsonl of=/dev/vda conv=fsync status=none")
    vm.sendline("sudo poweroff")
    vm.expect(pexpect.EOF, timeout=90)
    data = disk.read_bytes().rstrip(b"\0")
    args.output.write_bytes(data)
    print(f"\n{len(data.splitlines())} results in {args.output}")


if __name__ == "__main__":
    main()
