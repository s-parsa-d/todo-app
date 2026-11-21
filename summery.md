# DevOps Lab: Kubernetes Cluster State & Architecture Summary

> **Document Purpose:** Comprehensive state briefing and contextual guide for AI agents and engineers operating in this environment.

---

## 1. Project Purpose & Architecture

### Goal
Provide a production-grade, highly available, **fully offline / air-gapped** Kubernetes cluster running on a single Arch Linux hypervisor host (`arcsaad`).

### Infrastructure & Host Topology
- **Hypervisor / Controller:** Arch Linux host running QEMU/KVM (`libvirt`, `virt-manager`) and Ansible.
- **Network Isolation:** All guests reside solely on a single isolated libvirt bridge network (`10.10.10.0/24`). **No external NAT interfaces or internet access are connected to any VM.**
- **Offline Repository:** `/home/arcsaad/k8sRepo` on the Arch host contains all Debian `.deb` packages, container image archives (`k8s-core-images.tar`, `k8s-cilium-images.tar`), and Helm charts.

### Node Layout (8 Debian 13 "Trixie" VMs)
| Node Name | Role | IP Address | Notes |
|:---|:---|:---|:---|
| **`lb1`** | Load Balancer (Master) | `10.10.10.11` | Keepalived VIP: `10.10.10.10`, HAProxy frontend `:6443` |
| **`lb2`** | Load Balancer (Backup) | `10.10.10.12` | Keepalived VIP: `10.10.10.10`, HAProxy frontend `:6443` |
| **`cp1`** | Primary Control Plane | `10.10.10.21` | Initialized via `kubeadm init` |
| **`cp2`** | Control Plane Replica | `10.10.10.22` | Joined via `kubeadm join --control-plane` |
| **`cp3`** | Control Plane Replica | `10.10.10.23` | Joined via `kubeadm join --control-plane` |
| **`wn1`** | Worker Node | `10.10.10.31` | Joined via `kubeadm join` |
| **`wn2`** | Worker Node | `10.10.10.32` | Joined via `kubeadm join` |
| **`wn3`** | Worker Node | `10.10.10.33` | Joined via `kubeadm join` |

- **Kubernetes Version:** `v1.36.5`
- **Container Runtime:** `containerd://2.4.2` (`SystemdCgroup = true`, CRI plugin configured with local `pause:3.10.2`)
- **Networking / CNI:** Cilium `v1.20.4` with eBPF kube-proxy replacement enabled.

---

## 2. Issues Investigated & Fixes Applied

### A. Container Image Import Failure (`importImages.yml`)
- **Root Cause:** Worker nodes have 1 GB RAM, causing Debian systemd to size `/tmp` as a `tmpfs` (in-memory) capped at ~484 MB. `importImages.yml` staged both `k8s-core-images.tar` (140 MB) and `k8s-cilium-images.tar` (355 MB) into `/tmp` simultaneously, exceeding RAM capacity and failing with `[Errno 28] No space left on device`.
- **Fix Applied:**
  1. Staging directory changed to `image_dest: /var/tmp` (backed by the 26 GB persistent disk `/dev/vda1`).
  2. Added a pre-cleanup step to purge stranded archives from `/tmp` on all workers.
  3. Added an explicit digest tagging task (`ctr -n k8s.io images tag`) so Cilium images are tagged with their expected `@sha256:...` references (e.g. `quay.io/cilium/cilium:v1.20.4@sha256:20fe92e4c8...`), preventing `ImagePullBackOff` on offline nodes.

### B. Cluster Initialization & Join Failures (`initCluster.yml`)
- **Root Cause:** When the second network card (NAT DHCP) was disconnected, nodes lost their default gateway (`/proc/net/route`). Running `kubeadm init phase upload-certs` without arguments caused `kubeadm` to:
  1. Fail with `cannot use "0.0.0.0" as the bind address for the API Server` because it could not discover an interface default route.
  2. Attempt to query `https://dl.k8s.io` to check for version updates, hanging on connection timeouts.
- **Fix Applied:**
  1. Automated creation of a temporary `/tmp/kubeadm-upload-certs.yaml` on `cp1` explicitly declaring `kubernetesVersion: {{ k8s_version }}` and `localAPIEndpoint.advertiseAddress: {{ ansible_host }}`.
  2. Passed `--config=/tmp/kubeadm-upload-certs.yaml` to `kubeadm init phase upload-certs`.
  3. Extracted the 64-character hex certificate key cleanly via `regex_search('([a-f0-9]{64})')` into `cpJoinCmd`.

### C. CoreDNS CrashLoopBackOff in Isolated Network
- **Root Cause:** In an air-gapped network without upstream DNS, `/etc/resolv.conf` on the hosts contains no `nameserver` lines. CoreDNS crashed on startup with `plugin/forward: no nameservers found`.
- **Fix Applied:** Removed the `forward . /etc/resolv.conf` stanza from the `coredns` ConfigMap Corefile, allowing CoreDNS to resolve all internal `*.cluster.local` resources cleanly without attempting to forward external queries.

---

## 3. Current Live State

### Node Health
All 6 cluster nodes are in **`Ready`** status:
- `cp1`: `Ready`, `control-plane`
- `cp2`: `Ready`, `control-plane`
- `cp3`: `Ready`, `control-plane`
- `wn1`: `Ready`, worker
- `wn2`: `Ready`, worker
- `wn3`: `Ready`, worker

### Control Plane & Infrastructure Components
- **HAProxy & Keepalived:** Active and healthy on `lb1` (VIP holder) and `lb2`. Virtual IP `10.10.10.10:6443` successfully balances across `10.10.10.21:6443`, `10.10.10.22:6443`, and `10.10.10.23:6443`.
- **Etcd Cluster:** 3/3 static pods running in quorum across all control planes.
- **API Servers / Controller Managers / Schedulers:** Running and healthy across all 3 control planes.
- **Cilium CNI & Cilium-Envoy:** `1/1 Running` on every node; eBPF maps and routing functional.
- **CoreDNS:** Configured for offline operation and running.

---

## 4. Ground Rules & Instructions for Future AI Agents

1. **Strictly Respect Offline Constraints:** Nodes do NOT have internet access. Never execute `apt update`, `helm repo update`, `docker pull`, or curl external resources on the VMs. Any required artifacts must reside in `/home/arcsaad/k8sRepo`.
2. **Never Change System Layout/Architecture:** Do NOT attempt to restructure the network topology, IP scheme, Ansible layout, or OS packages unless directed by the owner.
3. **Keep Fixes Minimal & Idempotent:** Always use non-destructive checks (`kubectl get/describe`, `systemctl status`, `journalctl`, `crictl images`) before modifying playbooks or configs.
4. **Preserve Inventory as Source of Truth:** Read [inventory.ini](file:///home/arcsaad/DevOps/devops-lab/inventory.ini) and never hardcode conflicting IPs or usernames.
