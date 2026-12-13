#!/bin/sh
# Case control center: run once at power-on by the card's start script, from the card's small FAT drive
# (/boot-res/case). Builds one USB connection that carries both the picture function and a serial port, then starts
# the screen link (caselink) on that serial port. It first stops adb, which holds the USB port since boot step 80;
# the card's start script stops it right after anyway. If anything here fails, it puts USB back as it found it and
# returns, and the start script sets up picture mode exactly as before; the screen then works without the link.
# Steps and failures are noted in /data/case/setup.log.
#
# Updates: the PC can send new versions of caselink over the link; they land in /data/case/run. Each start uses that
# version and counts the start in /data/case/run/tries; caselink clears the count once it hears from the PC. After 3
# starts that never heard from the PC (crashes, or 3 power cycles), this script goes back to the card's own copy here.
# This script itself is never updated over the link: it stays the fixed starting point.

HERE=/boot-res/case
DATA=/data/case
RUN=$DATA/run
GADGET=/sys/kernel/config/usb_gadget/case
ADB_GADGET=/sys/kernel/config/usb_gadget/g1
UDC=4100000.udc-controller
PRODUCT=t113udisp1_R800x480_Ejpg5_Ergb16_Ergb32

mkdir -p $DATA
note() { read up rest < /proc/uptime; echo "$up s: $*" >> $DATA/setup.log; }

undo() {
    note "failed: $1; USB left to the start script (pictures only, no link)"
    cd /
    [ -e $GADGET/UDC ] && echo "" > $GADGET/UDC
    rm -f $GADGET/configs/c.1/Loopback.0 $GADGET/configs/c.1/acm.0
    rmdir $GADGET/configs/c.1/strings/0x409 $GADGET/configs/c.1 2>/dev/null
    rmdir $GADGET/functions/Loopback.0 $GADGET/functions/acm.0 $GADGET/strings/0x409 $GADGET 2>/dev/null
    exit 1
}

note "start, $(sha256sum $HERE/start.sh | cut -c1-12)"
/etc/init.d/adbd stop
[ -n "$(cat $ADB_GADGET/UDC 2>/dev/null)" ] && echo "" > $ADB_GADGET/UDC
insmod /lib/modules/5.4.61/f_udisp_drv.ko || undo "loading the picture function"
grep -q configfs /proc/mounts || mount -t configfs none /sys/kernel/config || undo "mounting configfs"
mkdir $GADGET || undo "creating the USB gadget"
cd $GADGET || undo "entering the USB gadget"
echo 0x303a > idVendor
echo 0x2986 > idProduct
echo 0x0200 > bcdDevice
echo 0x0200 > bcdUSB
echo 0xef > bDeviceClass
echo 0x02 > bDeviceSubClass
echo 0x01 > bDeviceProtocol
mkdir strings/0x409
echo 0123456789.0123456789.0123456789 > strings/0x409/serialnumber
echo $PRODUCT > strings/0x409/product
mkdir functions/Loopback.0 || undo "creating the picture function"
mkdir functions/acm.0 || undo "creating the serial port"
mkdir configs/c.1
ln -s functions/Loopback.0 configs/c.1/ || undo "adding the picture function"
ln -s functions/acm.0 configs/c.1/ || undo "adding the serial port"
echo $UDC > UDC || undo "connecting to USB"
[ -e /proc/udisp/xfz1986 ] || undo "the picture function made no /proc/udisp/xfz1986"
note "USB up: pictures and serial port"

pick_caselink() {
    tries=$(cat $RUN/tries 2>/dev/null || echo 0)
    if [ -f $RUN/caselink ] && [ "$tries" -lt 3 ]; then
        echo $((tries + 1)) > $RUN/tries && sync
        cp $RUN/caselink /tmp/caselink && ORIGIN=updated && note "using the updated caselink, start $((tries + 1)) of 3" && return 0
    fi
    [ -f $RUN/caselink ] && note "the updated caselink never reached the PC in 3 starts; using the card's own"
    cp $HERE/caselink /tmp/caselink && ORIGIN=card
}

(
    failures=0
    while [ $failures -lt 10 ]; do
        pick_caselink && chmod +x /tmp/caselink || { note "failed: copying caselink"; exit 0; }
        /tmp/caselink /dev/ttyGS0 $DATA $ORIGIN
        status=$?
        note "caselink ($ORIGIN) ended, status $status"
        [ $status = 3 ] || failures=$((failures + 1))
        sleep 2
    done
    note "caselink gave up after 10 failures; pictures carry on"
) </dev/null >/dev/null 2>&1 &
note "caselink started"
(
    sleep 30
    note "30 s later, after the start script's own USB steps: USB port '$(cat $GADGET/UDC)'" \
        "(empty: the old picture driver took it, no link); kernel: $(dmesg | grep -E 'udc|UDC|gadget' | tail -n 5 | tr '\n' '|')"
) </dev/null >/dev/null 2>&1 &
exit 0
