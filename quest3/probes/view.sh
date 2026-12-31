root=$1
vr=$root/opt/steamvr
pip list 2>/dev/null | grep -i capstone
sudo cp $vr/bin/linuxarm64/vrcompositor /tmp/vrc && sudo chmod a+r /tmp/vrc
python3 quest3/probes/refs.py /tmp/vrc 'system.HeadsetView' 'MirrorOverlay' 'Headset View' 'Prop_Screenshot' 'Failed to create mirror overlay' 'Capturing Mono2D' 'nverseDistort' 'PresentMirrorWindow' 'Mirror Begin' 'istortion mesh' 'screenshot type'
strings -n 6 /tmp/vrc | grep -i -E 'invers|distort' | grep -v -E '\.spv|^_Z|^[0-9]*N' | sort -u | head -120
for name in distort_none_vs distort_none_ps distort_none_ps_gamma distort_none_ps_layered distort_geom_vs geom_vs distort_ps_scene unlit_2x_downsample_lanczos2_ps; do
  echo "== $name"
  spirv-cross $vr/resources/shaders/vulkan/$name.spv --vulkan-semantics 2>&1 | head -90
done
