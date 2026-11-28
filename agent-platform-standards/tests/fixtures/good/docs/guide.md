# Guide

## Placeholders and ranges

Set `password: <PASSWORD>` and push to <ACR_NAME>.azurecr.io from your own machine.
The documentation addresses are 192.0.2.10 and 2001:db8::1, and the site is example.com.
Services resolve as demo.default.svc.cluster.local inside a cluster.
The tenant is 00000000-0000-0000-0000-000000000000.

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: demo
stringData:
  username: ${DEMO_USER}
  password: REPLACE_ME
```
