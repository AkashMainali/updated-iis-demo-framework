# Vendored from ai-demo-stack-aws

These manifests are copied unchanged from https://github.com/sankat447/ai-demo-stack-aws
(`gitops/config/platform/` and `gitops/namespaces/platform-infra.yaml`, commit 2202a1a). They are the operator subscriptions, channels and
custom resources of that stack: RHOAI (stable channel), the DataScienceCluster, Serverless and Knative
Serving, Service Mesh, Kiali, Tempo, Authorino, Pipelines, Node Feature Discovery, the NVIDIA GPU
Operator and ClusterPolicy, and the AWS EFS CSI driver.

`roles/ocp_stack` applies them in order. The ArgoCD annotations in them are harmless and left as they are.
To follow the upstream stack, copy the files again and update the commit above. Do not edit them here.
