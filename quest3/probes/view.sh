root=$1
vr=$root/opt/steamvr
ls $vr $vr/bin $vr/bin/linuxarm64 $vr/resources/shaders/vulkan 2>/dev/null | head -400
for file in $vr/bin/linuxarm64/vrcompositor $vr/bin/linuxarm64/vrclient.so $vr/bin/linuxarm64/vrserver $vr/bin/vrclient.so; do
  [ -f "$file" ] || continue
  echo "== $file $(stat -c %s "$file")"
  strings -n 5 "$file" | grep -i -E 'headset.?view|screenshot|mirror|cropped|blendrange|Eye.*Flip|flip' | sort -u | head -150
done
grep -rn -i -E 'headsetview|screenshot|mirrorView' $vr/resources/settings $vr/drivers/*/resources/settings $root/usr/share/deckard 2>/dev/null | cut -c1-300 | head -60
find $root -iname '*frame*hmd*' 2>/dev/null | head -20
