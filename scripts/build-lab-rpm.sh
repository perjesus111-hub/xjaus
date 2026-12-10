#!/usr/bin/bash
# Private data-only RPM experiment. Not a product packaging entrypoint.
set -euo pipefail
export PATH=/usr/bin:/usr/sbin LC_ALL=C
umask 077
[[ $# == 2 && $EUID != 0 ]] || exit 64
input=$(/usr/bin/realpath -e -- "$1")
[[ -f $input && ! -L $1 ]] || exit 65
pin=b8fef686a4ed7ea3c82aeed6bec806fb6ad22f2bce52243252616948a2fc0935
[[ $(/usr/bin/stat -c %s -- "$input") == 936549 ]] || exit 65
digest=$(/usr/bin/sha256sum < "$input")
[[ ${digest%% *} == "$pin" ]] || exit 65
/usr/bin/rpm -V --noscripts bash coreutils rpm rpm-build rpm-libs glibc bubblewrap strace cpio diffutils findutils sed file-libs gzip
/usr/bin/mkdir -m 700 -- "$2"
out=$(/usr/bin/realpath -e -- "$2")
/usr/bin/cp -- "$input" "$out/input.zip"
printf '%s  %s\n' "$pin" "$out/input.zip" | /usr/bin/sha256sum -c -
/usr/bin/cat > "$out/lab.spec" <<'SPEC'
Name: xjaus-private-lab-inspection
Version: 1.2.5
Release: 1
Summary: Private dependency inspection data, not the XJAUS app
License: MIT OR Apache-2.0
BuildArch: noarch
AutoReqProv: no
%global __spec_install_post %{nil}
%description
Data-only copy of the exact sealed inspection ZIP. Not a runnable app.
%install
/usr/bin/mkdir -p "%{buildroot}/usr/share/xjaus-private-lab-inspection"
/usr/bin/cp /input.zip "%{buildroot}/usr/share/xjaus-private-lab-inspection/lab-inspection.zip"
%files
%attr(0644,root,root) /usr/share/xjaus-private-lab-inspection/lab-inspection.zip
SPEC
mounts=()
for tool in bash mkdir cp rm rpmbuild chmod mktemp find sort diff sed cat gzip; do
  mounts+=(--ro-bind "/usr/bin/$tool" "/usr/bin/$tool")
done
/usr/bin/timeout 60 /usr/bin/strace -f -s 512 -e trace=process,network -o "$out/build.trace" \
  /usr/bin/bwrap --unshare-net --unshare-pid --unshare-ipc --die-with-parent --cap-drop ALL \
  --clearenv --setenv HOME /nonexistent --setenv PATH /usr/bin --setenv LC_ALL C \
  --setenv SOURCE_DATE_EPOCH 1796256000 --ro-bind /usr/lib /usr/lib \
  --ro-bind /usr/lib64 /usr/lib64 --symlink usr/lib64 /lib64 --symlink usr/bin /bin \
  "${mounts[@]}" --symlink bash /usr/bin/sh --dev /dev --proc /proc \
  --tmpfs /tmp --symlink /tmp /var/tmp --dir /etc \
  --ro-bind /usr/share/misc/magic.mgc /usr/share/misc/magic.mgc \
  --ro-bind "$out/input.zip" /input.zip --ro-bind "$out/lab.spec" /lab.spec \
  --bind "$out" /work --chdir /work \
  /usr/bin/rpmbuild --rcfile /usr/lib/rpm/rpmrc --macros /usr/lib/rpm/macros \
  --define '_topdir /work' --define '_buildhost private.lab' \
  --define 'use_source_date_epoch_as_buildtime 1' --define 'clamp_mtime_to_source_date_epoch 1' \
  -bb --nodeps /lab.spec
pkg=$out/RPMS/noarch/xjaus-private-lab-inspection-1.2.5-1.noarch.rpm
member=/usr/share/xjaus-private-lab-inspection/lab-inspection.zip
members=$(/usr/bin/rpm -qpl "$pkg")
scriptlets=$(/usr/bin/rpm -qp --scripts "$pkg")
triggers=$(/usr/bin/rpm -qp --triggers --filetriggers "$pkg")
[[ $members == "$member" && -z $scriptlets && -z $triggers ]]
/usr/bin/rpm -K --nosignature "$pkg"
/usr/bin/rpm2cpio "$pkg" | /usr/bin/cpio --quiet -i --to-stdout ".$member" > "$out/readback.zip"
/usr/bin/cmp -- "$out/input.zip" "$out/readback.zip"
/usr/bin/sha256sum -- "$pkg" "$out/readback.zip"
