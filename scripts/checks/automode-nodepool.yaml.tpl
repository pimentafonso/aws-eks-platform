# Free plan check: will EKS Auto Mode launch a node of INSTANCE_TYPE?
# Applied to the check cluster only, with INSTANCE_TYPE substituted by sed.
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: freeplan-check
spec:
  template:
    spec:
      nodeClassRef:
        group: eks.amazonaws.com
        kind: NodeClass
        name: default
      requirements:
        - key: node.kubernetes.io/instance-type
          operator: In
          values: ["INSTANCE_TYPE"]
        - key: karpenter.sh/capacity-type
          operator: In
          values: ["on-demand"]
  limits:
    cpu: "2"
---
apiVersion: v1
kind: Pod
metadata:
  name: freeplan-check
  namespace: default
spec:
  nodeSelector:
    node.kubernetes.io/instance-type: INSTANCE_TYPE
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 65535
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: pause
      image: registry.k8s.io/pause:3.10
      resources:
        requests: { cpu: 50m, memory: 16Mi }
        limits: { memory: 16Mi }
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: { drop: ["ALL"] }
