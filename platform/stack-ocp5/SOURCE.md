# stack-ocp5

Manifests for OpenShift 5.0 with OpenShift AI 3.x. Written for this project from Red Hat's RHOAI 3.4 install
requirements (datasciencecluster v2, cert-manager as the KServe dependency, KServe Standard mode) and NVIDIA's
GPU Operator support table (26.7.x lists OpenShift 5.0).

efs-csi, nfd and the GPU files are copies of the ai-demo-stack-aws files in ../stack (unchanged).
Operator channels for OpenShift AI and the GPU Operator are chosen at run time from the cluster's catalog.
