#!/bin/bash
# Called by .github/workflows/oracle-rebuild.yml. Creates the two free A1 servers at FULL size only (owner 2026-12-13: never smaller):
# 2 OCPU / 12 GB each, sham-web 50 GB + sham-pro 50 GB = the remaining 100 GB free block storage (preserving sham-micro & sham-micro-2). Oracle Frankfurt is often out of A1 capacity,
# so every run tries each availability domain and fault domain once, then the next run tries again. Free only: no paid or preemptible shape.
set -u
cd "$(dirname "$0")"
[ -n "${OCI_CLI_USER:-}" ] && [ -n "${OCI_CLI_KEY_CONTENT:-}" ] || { echo "OCI secrets are not set yet: nothing to do"; exit 0; }
T="$OCI_CLI_TENANCY"
SUBNET=ocid1.subnet.oc1.eu-frankfurt-1.aaaaaaaa6rl45xchtk6shubyrpmg7dblnxg37s4rzq4rzbs755wbyt4qkf5a
IMG=$(oci compute image list -c "$T" --operating-system "Canonical Ubuntu" --operating-system-version "24.04" --shape VM.Standard.A1.Flex \
      --sort-by TIMECREATED --sort-order DESC --limit 1 --query 'data[0].id' --raw-output)
[ -n "$IMG" ] || { echo "no Ubuntu 24.04 ARM image found"; exit 1; }
have(){ oci compute instance list -c "$T" --display-name "$1" --query "length(data[?\"lifecycle-state\"!='TERMINATED'])" --raw-output 2>/dev/null; }
for name in sham-web sham-pro; do
  n=$(have $name); if [ "${n:-0}" -ge 1 ] 2>/dev/null; then echo "$name exists"; continue; fi
  disk=50  # fit both sham-web and sham-pro inside the remaining 100 GB Always Free quota alongside the two 50 GB micro servers
  { echo '#!/bin/bash'; cat common.sh $name.sh; } > /tmp/$name.userdata
  for ad in 1 2 3; do for fd in 1 2 3; do
    out=$(oci --no-retry compute instance launch -c "$T" --availability-domain "VrIq:EU-FRANKFURT-1-AD-$ad" --fault-domain "FAULT-DOMAIN-$fd" \
      --shape VM.Standard.A1.Flex --shape-config '{"ocpus":2,"memoryInGBs":12}' --image-id "$IMG" --subnet-id "$SUBNET" --assign-public-ip true \
      --display-name $name --hostname-label $name --boot-volume-size-in-gbs $disk --ssh-authorized-keys-file admin.pub \
      --user-data-file /tmp/$name.userdata 2>&1)
    if echo "$out" | grep -q '"lifecycle-state"'; then echo "CREATED $name in AD$ad FD$fd"; echo "created=$name" >> "${GITHUB_OUTPUT:-/dev/null}"; break 2; fi
    echo "$name AD$ad FD$fd: $(echo "$out" | grep -o '"message": "[^"]*' | head -1)"
    sleep 40
  done; done
done
