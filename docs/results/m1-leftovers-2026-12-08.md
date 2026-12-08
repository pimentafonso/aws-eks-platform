# M1: leftover check, 8 December 2026, 18:10:48 UTC

After the reaper test. `python src/reaper/handler.py --check` with the
`ahwp` profile, which reads every kind the reaper knows (EKS clusters, RDS
instances, load balancers, NAT gateways, interface endpoints, flow logs,
instances, Elastic IPs, volumes) from its own service:

```
0 billable project resource(s) found.
exit 0
```

`aws ec2 describe-addresses --filters Name=tag:Project,Values=aws-eks-platform`:
0 addresses.

The Resource Groups Tagging API, filtered on `Project=aws-eks-platform`,
lists six ARNs (account ID removed):

```
arn:aws:sns:eu-west-1:<account>:eksp-alerts
arn:aws:s3:::<account>-eksp-tfstate
arn:aws:logs:eu-west-1:<account>:log-group:/aws/lambda/eksp-reaper
arn:aws:lambda:eu-west-1:<account>:function:eksp-reaper
arn:aws:ec2:eu-west-1:<account>:instance/i-086c88ffaede721b8
arn:aws:ec2:eu-west-1:<account>:instance/i-08b54264319ca886d
```

The first four are the always-on account root, kept on purpose. The two
instances are the M0 Free plan check instances, terminated that morning:
`aws ec2 describe-instances` with their IDs returns nothing, so EC2 no
longer knows them. The tagging API keeps listing deleted resources for a
while, as the network lab found on 18 November 2026; that is why the reaper
reads each service instead.

Nothing billable is left beyond the account root.
