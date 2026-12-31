# Face on a Raspberry Pi

How to run Face on a Raspberry Pi 5 with k3s, with the photos on a Synology NAS in the same network. The commands start on your Mac, in the main folder of this repo.

`anna@raspberrypi.local`, `face.example.com` and addresses such as `192.0.2.10` are examples. Use your own.

**You need**

- a Raspberry Pi 5 with 8 or 16 GB, a 64-bit Raspberry Pi OS and an SSD that it starts from
- k3s on it, with Traefik, which k3s brings along, and [cert-manager](https://cert-manager.io) with an issuer for your certificates
- a name for Face, such as `face.example.com`, that leads to the address of the Pi in your home network
- an ARM64 computer with Docker and `ssh`, such as a Mac with Apple silicon. It builds Face and copies it to the Pi. No online service gets a copy.

## 1. Prepare the NAS

In DSM 7, as an administrator:

1. **Turn on NFS.** Control Panel > File Services > NFS: turn it on, and choose NFSv4.1 as the maximum.
2. **Make a folder for uploads.** Control Panel > Shared Folder > Create: `face-uploads`. Face keeps its uploads there as ordinary files.
3. **Let the Pi read the photos.** Choose the shared folder with your photos, then Edit > NFS Permissions > Create:
   - Hostname or IP: the address of the Pi, and nothing wider
   - Privilege: **Read-Only**
   - Squash: Map all users to admin
4. **Let the Pi write uploads.** The same for `face-uploads`, but with the privilege **Read/Write**.

"Map all users to admin" is needed because the NAS does not know the user that Face runs as. The Pi can still only do what the privilege says.

Give the Pi and the NAS fixed addresses in your router. DSM shows the full path of each folder, such as `/volume1/photos`, at the bottom of the NFS Permissions page.

## 2. Connect the NAS

The Pi connects the two folders itself, not k3s. So Face also starts while the NAS is off, and sees it as soon as it is back.

```sh
scp deploy/k3s/pi/* anna@raspberrypi.local:/tmp/
ssh anna@raspberrypi.local
```

Then on the Pi:

```sh
sudo apt install nfs-common
sudo mkdir -p /mnt/face/photos/nas /mnt/face/uploads/nas
sudo cp /tmp/mnt-face-* /etc/systemd/system/
sudo nano /etc/systemd/system/mnt-face-photos-nas.mount     # the line "What="
sudo nano /etc/systemd/system/mnt-face-uploads-nas.mount    # the line "What="
sudo systemctl daemon-reload
sudo systemctl enable --now mnt-face-photos-nas.automount mnt-face-uploads-nas.automount
```

Try it out. The first command shows your folders, and the second one has to fail:

```sh
ls /mnt/face/photos/nas
sudo touch /mnt/face/photos/nas/test
```

- **Keep `ro` in the file for the photos.** It is what stops Face from changing them. `make deploy` refuses to go on without it.
- **Do not change who may write to `/mnt/face`.** Only root may. Otherwise uploads could end up below the NAS, on the Pi, while the NAS is off.

## 3. Prepare the Pi

`make deploy` runs k3s through `sudo`, which must not ask for a password. Raspberry Pi OS is often set up like that. If yours is not, allow it for k3s only:

```sh
echo "$USER ALL=(root) NOPASSWD: /usr/local/bin/k3s" | sudo tee /etc/sudoers.d/face
```

Whoever can log in as this user can then do everything on the Pi, through k3s.

## 4. Fill in your settings

```sh
cp -R deploy/k3s/example deploy/k3s/mine
```

Git ignores the folder `mine`, so your addresses stay with you. Keep a copy of it somewhere safe.

| File | What to fill in |
|---|---|
| `settings.env` | The address of Face, and of [iam](https://github.com/rarugitu/iam) if you use it. The README says what to enter in iam, under "Add your family". |
| `kustomization.yaml` | The name and kind of your issuer. Also which of the two files below counts. |
| `iam-in-this-cluster.yaml` | Nothing. It is for an iam in the same k3s. |
| `iam-elsewhere.yaml` | The address of the computer that iam runs on. |

There is no password to fill in. The first `make deploy` makes one for the database and keeps it in k3s.

## 5. Start it

```sh
make deploy PI=anna@raspberrypi.local
```

The first time takes several minutes. At the end it shows the address of Face. **Open it right away and create the first account.** Until then, anyone in your network could do that.

When something is wrong, the last line says what, and the lines above it show what k3s reported.

## Update

```sh
git pull
make deploy PI=anna@raspberrypi.local
```

This also gets the newest security updates for Python, Debian and Postgres, so run it about once a month, even when Face itself has not changed. Face is off for about a minute. It updates the database too, and there is no way back to an older version except a backup.

Changes to your settings also need `make deploy`.

## The first scan

With many photos, the first scan can take the Pi very long. Your Mac can help: see "Let your Mac help with a long scan" in the README.

## When the NAS is off

- Searching, names and previews work as always. They are on the SSD of the Pi.
- Originals cannot be opened, and Face says so. Uploads are refused.
- Nothing is removed from the library. New photos are found once the NAS is back. There is nothing to restart. It can take a few minutes, or press the button on the "Photo folder" page.

**The disks of the NAS never sleep** if Face looks for new photos every 15 minutes. To let them sleep, set `FACE_CHECK_FOLDER_MINUTES` in `settings.env` to a longer time, such as 720 for twice a day, or to 0. The "Photo folder" page has a button to look at any time.

## Where everything is

| What | Where |
|---|---|
| Your photos | On the NAS. Face only reads them. |
| Uploads | On the NAS, in `face-uploads/uploads` |
| Names, faces and accounts | In the database, on the SSD of the Pi |
| Previews | On the SSD of the Pi |

k3s keeps the last two in `/var/lib/rancher/k3s/storage`. They stay there even when someone deletes Face from k3s.

**There is no backup on the Pi yet.** `make backup` and `make restore` only work with Docker Compose. Nightly backups to the NAS (T33) are still to be built. A library from the Mac cannot be moved here: the Pi starts with a new scan. Until then, do not put work into this library that you cannot lose.

## Memory

| Part | At most | Enough for |
|---|---|---|
| Server | 1920 MiB | An upload or a photo in the viewer with about 50 megapixels, and one to search with of the same size, all at the same time |
| Scanner | 1344 MiB | A photo with about 100 megapixels |
| Database | 512 MiB | The whole library |

Together that is 3.96 GB. A larger photo is skipped or refused, and nothing else stops. On a Pi with 16 GB you can allow more. Add this to the `patches` in `mine/kustomization.yaml`:

```yaml
  - target: { kind: Deployment, name: scanner }
    patch: |
      - op: replace
        path: /spec/template/spec/containers/0/resources/limits/memory
        value: 3Gi
```

## Network rules

k3s refuses every connection that Face does not need. The scanner and the database reach nothing outside, and the server only iam. The scanner does not start before it is really cut off. If `make deploy` says that it is not:

- k3s must not run with `--disable-network-policy`.
- A part of Linux may be missing. `sudo journalctl -u k3s | grep -A 3 "Aborting sync"` on the Pi then shows errors.

**Large uploads over a slow connection.** Traefik gives an upload 60 seconds, for everything that runs in your k3s. If large photos fail from outside your home, put this into `/var/lib/rancher/k3s/server/manifests/traefik-config.yaml` on the Pi. If that file exists already, add to it.

```yaml
apiVersion: helm.cattle.io/v1
kind: HelmChartConfig
metadata:
  name: traefik
  namespace: kube-system
spec:
  valuesContent: |-
    ports:
      websecure:
        transport:
          respondingTimeouts:
            readTimeout: 600s
```

## Looking into it

On the Pi:

```sh
sudo k3s kubectl --namespace face get pods
sudo k3s kubectl --namespace face logs deployment/server
sudo k3s kubectl --namespace face logs deployment/scanner
```
