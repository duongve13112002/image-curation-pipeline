# N083 Kubernetes PersistentVolumes access modes

- **Source:** https://kubernetes.io/docs/concepts/storage/persistent-volumes/
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (access-mode section read in full, the rest partly)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

ReadWriteOnce: read-write by a single node (several pods on that node may use it). ReadOnlyMany: many nodes, read-only. ReadWriteMany: many nodes, read-write. ReadWriteOncePod (stable in v1.29): a single Pod in the cluster. Access modes do not enforce write protection once the storage is mounted. Support depends on the CSI driver. The access-modes table lists ReadWriteMany for NFS, CephFS and AzureFile and none for iSCSI, FC, RBD, HostPath and vSphereVolume; CSI and FlexVolume support depends on the driver.

## Caveats

No official sentence that performance depends on the CSI driver was found; that is an inference. Benchmark on the target cluster.
