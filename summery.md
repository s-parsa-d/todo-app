# DevOps Lab: Kubernetes Cluster State & Architecture Summary

> **Document Purpose:** Contextual guide for AI agents and engineers operating in the 4-node offline Kubernetes lab. (The previous 8-node HA lab files are archived in [oldLab/](file:///home/arcsaad/DevOps/devops-lab/oldLab/).)

---

## 1. Project Purpose & Architecture

### Goal
Provide an offline / air-gapped Kubernetes lab running on a single Arch Linux hypervisor host (`arcsaad`), streamlined to 4 VMs so each VM receives more CPU and RAM.

### Infrastructure & Host Topology
- **Hypervisor / Controller:** Arch Linux host running QEMU/KVM (`libvirt`, `virt-manager`) and Ansible.
- **Network Isolation:** All guests reside on an isolated libvirt bridge network (`10.10.10.0/24`).
- **Offline Repository:** `/home/arcsaad/k8sRepo` on the Arch host contains all Debian `.deb` packages, container image archives (`k8s-core-images.tar`, `k8s-cilium-images.tar`), and Helm charts (`cilium-1.20.4.tgz`).

### Node Layout (4 Debian VMs)
| Node Name | Role | IP Address | Notes |
|:---|:---|:---|:---|
| **`lb1`** | Load Balancer | `10.10.10.11` | HAProxy frontend `:6443` forwarding to `cp1:6443` (no Keepalived/VIP needed with single LB) |
| **`cp1`** | Control Plane | `10.10.10.21` | Initialized via `kubeadm init` with `--control-plane-endpoint=10.10.10.11:6443` |
| **`wn1`** | Worker Node | `10.10.10.31` | Joined via `kubeadm join` |
| **`wn2`** | Worker Node | `10.10.10.32` | Joined via `kubeadm join` |

- **Kubernetes Version:** `v1.36.5`
- **Container Runtime:** `containerd` (`SystemdCgroup = true`)
- **Networking / CNI:** Cilium `v1.20.4` with eBPF kube-proxy replacement enabled and `operator.replicas=1`.

---

## 2. Architecture Updates & Automation Improvements

1. **Single Load Balancer (No Keepalived / VIP):**
   - Removed `lb2`, `keepalived`, VRRP VIP (`10.10.10.10`), and `net.ipv4.ip_nonlocal_bind`.
   - `lb1` (`10.10.10.11:6443`) serves directly as the Kubernetes `--control-plane-endpoint` and Cilium `k8sServiceHost`.
   - HAProxy timeouts (`client`, `server`, `tunnel`) increased to `1h` to avoid dropping long-lived `kubectl` watches/exec streams.
2. **Single Control Plane (`cp1`):**
   - Removed `cp2`/`cp3`, `--upload-certs`, `kubeadm init phase upload-certs`, and secondary control-plane join steps.
   - Set Cilium `operator.replicas=1` to conserve worker resources.
3. **Dynamic Inventory References & Idempotency:**
   - `/etc/hosts`, HAProxy backends, and API endpoint IP are derived dynamically from [inventory.ini](file:///home/arcsaad/DevOps/devops-lab/inventory.ini).
   - Hostname enforcement (`ansible.builtin.hostname`) ensures cloned VMs match their inventory names before `kubeadm` runs.
   - `containerd` and `haproxy` only restart when their configs change; worker join tokens are only generated when at least one worker is unjoined; Cilium digest tagging skips already-tagged references.
   - Fixed `installOfflinePackages.yml` local `.deb` discovery when `lb1` already has packages installed but other nodes still need them.
4. **Automated Offline CoreDNS Fix:**
   - `initCluster.yml` automatically removes `forward . /etc/resolv.conf` from the `coredns` ConfigMap `Corefile` and restarts CoreDNS if modified, preventing `plugin/forward: no nameservers found` crashes on offline nodes.

---

## 3. Ground Rules

1. **Strictly Respect Offline Constraints:** Non-internet nodes cannot pull packages or images. Keep artifacts in `/home/arcsaad/k8sRepo`.
2. **Preserve Inventory as Source of Truth:** Read [inventory.ini](file:///home/arcsaad/DevOps/devops-lab/inventory.ini) and never hardcode conflicting IPs or usernames.
3. **Keep Fixes Minimal & Idempotent:** Use non-destructive checks (`kubectl get/describe`, `systemctl status`, `journalctl`, `crictl images`) before modifying playbooks or configs.
