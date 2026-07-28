
## Datasets
clonar los datos al sub-directorio jailbreak

```bash
rclone sync -v drive:DATA/jailbreak jailbreak --exclude "*.{npy,h5}"
```
