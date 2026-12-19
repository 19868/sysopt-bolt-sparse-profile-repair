FROM project1-runtime-base@sha256:ab2e086024d45bf16e5e10eddc96bace93ddf97dbfdfcdd15934f761a209dab8
WORKDIR /opt/project1
ENV PYTHONDONTWRITEBYTECODE=1
COPY artifacts/bin/llvm-bolt /usr/local/bin/llvm-bolt
COPY artifacts/lib/libbolt_rt_instr.a /usr/local/lib/libbolt_rt_instr.a
COPY artifacts/tools/llvm-mc artifacts/tools/FileCheck /usr/local/bin/
COPY artifacts/tools/link_fdata.py artifacts/tools/sparse-profile-repair.s tools/
COPY artifacts/fixtures/ fixtures/
COPY BASELINE LICENSE-LLVM.txt ./
COPY patches/project1.patch patches/
COPY real-baseline/ablation.py real-baseline/repair_mvp.py real-baseline/repair_v1_forensics.py real-baseline/lua.lua real-baseline/
COPY scripts/verify_delivery.py scripts/
ENTRYPOINT ["python3", "scripts/verify_delivery.py"]
