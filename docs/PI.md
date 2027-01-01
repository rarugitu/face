# Face on a Raspberry Pi

How to run Face on a Raspberry Pi 5 with k3s, with the photos on a Synology NAS in the same network. The commands start on your Mac, in the main folder of this repo.

`anna@raspberrypi.local`, `face.example.com` and addresses such as `192.0.2.10` are examples. Use your own.

**You need**

- a Raspberry Pi 5 with 8 or 16 GB, a 64-bit Raspberry Pi OS and an SSD that it starts from
- k3s on it, which may run other things too, with Traefik, which k3s brings along, and [cert-manager](https://cert-manager.io) with an issuer for your certificates
- a name for Face, such as `face.example.com`, that leads to the address of the Pi in your home network
- an ARM64 computer with Docker and `ssh`, such as a Mac with Apple silicon. It builds Face and copies it to the Pi. No online service gets a copy.

## 1. Prepare the NAS

`docs/NAS.md` explains it step by step: one user on the NAS for Face, who may read your photo folders and write to `face-uploads` and `face-backups`. Come back with the address of the NAS, the names of the folders and the password of that user.

## 2. Connect the NAS

The Pi connects the folders itself, not k3s. So Face also starts while the NAS is off, and sees it as soon as it is back. A small program, `face-nas`, sets this up from a list of folders. On your Mac:

```sh
scp deploy/k3s/pi/face-nas anna@raspberrypi.local:/tmp/
ssh anna@raspberrypi.local
```

Then on the Pi:

```sh
sudo apt install cifs-utils
sudo install -m 755 /tmp/face-nas /usr/local/sbin/face-nas
sudo face-nas                               # makes the list, with examples
sudo nano /etc/face/nas-folders             # fill in your NAS and your folders
sudo face-nas                               # asks for the password, and connects them
```

The list looks like this:

```
nas = 192.0.2.10
user = face

photos/Family = photo
photos/Anna = homes/anna/Photos

uploads = face-uploads
backups = face-backups
```

- **Left:** `photos/` and the name that Face shows for this folder. It can hold spaces and letters of any language. **Do not change it later**, because Face would take it for another folder.
- **No photos yet?** Leave out the lines with `photos/`. Face then only shows uploads, and you can add folders at any time.
- **Right:** the shared folder on the NAS, and the folder inside it if you do not want all of it. Leave out `/volume1`. Commas do not work.

At the end, `face-nas` tries out every folder and says what is wrong. It is right when each line says "Connected". Then try this, which has to fail:

```sh
sudo touch "/mnt/face/photos/nas/Family/test"
```

**Later changes**

| You want to | Do this on the Pi |
|---|---|
| Add a folder | Give the user `face` the right to read it on the NAS, add a line to the list, and run `sudo face-nas`. Face finds it by itself. The other folders stay connected. |
| Take a folder away | Delete its line, and run `sudo face-nas`. Its photos stay in the library. The "Photo folder" page then shows it under "No longer connected". There you can remove its photos from the library, with the names of the faces. |
| Change the password | Change it on the NAS, then run `sudo face-nas password` right away. Until then the Pi goes on trying with the old one, and the NAS may block its address. Then take it off the block list, see the end of `docs/NAS.md`. |

**Good to know**

- **The password** is only in `/etc/face/nas-password`, which only root can read. It never gets to k3s or to Face.
- **The Pi connects photos read-only**, whatever the rights on the NAS are. `make deploy` refuses to go on without that.
- **Everything between the Pi and the NAS is encrypted.** The NAS must allow SMB 3 and encryption for that.
- **Moving photos from one folder to another** keeps their faces and names, once Face has looked through both folders.
- **An empty folder is reported as a problem**, because that is also what a folder looks like when it is not connected. If you have emptied one on purpose, take it off the list.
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
| `settings.env` | Your time zone, the address of Face, and of [iam](https://github.com/rarugitu/iam) if you use it. The README says what to enter in iam, under "Add your family". |
| `kustomization.yaml` | The name and kind of your issuer. Also which of the two files below counts. |
| `iam-in-this-cluster.yaml` | Nothing. It is for an iam in the same k3s. |
| `iam-elsewhere.yaml` | The address of the computer that iam runs on. The file also says what to do if iam is behind a service such as Cloudflare. |

There is no password to fill in. The first `make deploy` makes one for the database and keeps it in k3s.

**Other things in your k3s** stay as they are. Face uses only its own namespace `face`, and four names that count for the whole k3s: the StorageClass `face-ssd` and the volumes `face-photos`, `face-uploads` and `face-backups`. If something else has one of these names, `make deploy` stops before it changes anything. Face also has its own Postgres, and does not touch another one.

## 5. Start it

```sh
make deploy PI=anna@raspberrypi.local
```

The first time takes several minutes. At the end it shows the address of Face. **Open it right away and create the first account.** Until then, anyone in your network could do that.

When something is wrong, the last line says what, and the lines above it show what k3s reported.

## Several computers in one k3s

Everything of Face runs on the computer that you name after `PI=`, because its images, its library and the folders of the NAS are only there. So run `face-nas` on that one, and always name the same one. It has to be one where `sudo k3s kubectl get nodes` works.

If `make deploy` says that the library is on another computer, name that one. If Face has never worked there, so that **no names, faces or accounts are lost,** you can start over, see "Take Face away again".

## Update

```sh
git pull
make deploy PI=anna@raspberrypi.local
```

This also gets the newest security updates for Python, Debian and Postgres, so run it about once a month, even when Face itself has not changed. Face is off for about a minute. It updates the database too, and there is no way back to an older version except a backup. So make one right before: see "Daily backups".

Changes to your settings also need `make deploy`.

**Without building:** GitHub builds Face too, after each change on `main` has passed all checks. This downloads the images from there, and copies them to the Pi:

```sh
git pull
make deploy PI=anna@raspberrypi.local FROM=ghcr
```

- It takes the images of exactly the commit that you have here. If GitHub has none for it, because the checks still run or have failed, it says so and changes nothing.
- If the images are private, run `docker login ghcr.io` once on your computer. The password is a GitHub token that may read packages (`read:packages`).
- The security updates are those from the day when GitHub built the images. Without `FROM`, you get the newest ones.

## The first scan

With many photos, the first scan can take the Pi very long. Your Mac can help: see "Let your Mac help with a long scan" in the README.

**With very many photos:** Face first makes a list of all files. 100,000 files take seconds for Face itself, and longer for the NAS to answer. Scanning starts after that.

## When the NAS is off

- The "Photo folder" page says which folder is not available. The others are checked and scanned as always.
- Searching, names and previews work as always. They are on the SSD of the Pi.
- Originals cannot be opened, and Face says so. Uploads are refused.
- Nothing is removed from the library. New photos are found once the NAS is back. There is nothing to restart. It can take a few minutes, or press the button on the "Photo folder" page.

## Quiet hours

The disks of the NAS can hardly sleep while Face looks for new photos every 15 minutes. So Face does not look between 21:00 and 7:00. Change this in `mine/settings.env`:

- `FACE_QUIET_HOURS`: such as `22:30-6:00`. Without this line, Face looks at any time.
- `FACE_TIME_ZONE`: your time zone. The daily backup uses it too.
- `FACE_CHECK_FOLDER_MINUTES`: how often Face looks during the day. 720 is twice a day, and 0 is never.

**These still wake the disks at night:** someone who opens an original or uploads a photo, the button on the "Photo folder" page, and a long scan that has not finished. The backup runs at 7:30, after the quiet hours. If yours end later, add this to the `patches` in `mine/kustomization.yaml`:

```yaml
  - target: { kind: CronJob, name: backup }
    patch: |
      - { op: replace, path: /spec/schedule, value: "30 9 * * *" }
```

The NAS itself decides when its disks go to sleep: in DSM, under **Control Panel > Hardware & Power > HDD Hibernation**. Other programs on the NAS can keep them awake too.

## Where everything is

| What | Where |
|---|---|
| Your photos | On the NAS. Face only reads them. |
| Uploads | On the NAS, in `face-uploads/uploads` |
| Names, faces and accounts | In the database, on the SSD of the Pi |
| Previews | On the SSD of the Pi |
| Backups of the database | On the NAS, in `face-backups` |

k3s keeps the database and the previews in `/var/lib/rancher/k3s/storage`, unless its ConfigMap `local-path-config` names another folder. They stay there even when someone deletes Face from k3s.

A library from the Mac cannot be moved here: the Pi starts with a new scan.

## Daily backups

Every morning at 7:30, in the time zone from your settings, Face saves its database in `face-backups` on the NAS: names, answers, faces and accounts. If the Pi was off then, it does that once it is on again, until 20:30.

- **Not in a backup:** your photos and uploads, because they are on the NAS already, and previews, because Face can make them again. **So the NAS needs a backup of its own,** on another disk. If it breaks, the photos and the backups are gone together.
- **Checked.** Each backup is read again before it gets its name. A name such as `face-nightly-2027-01-31-023000-utc.tar` holds the date and time in UTC.
- **Old ones are deleted:** Face keeps those of the last 7 days, the last one of each of 4 weeks, and the last one of each of 6 months. It deletes only its own files, and only after a new backup has succeeded. So someone you delete from Face can still be in a backup for about 6 months.
- **When something is wrong,** Face tells you on every page after you log in as the owner. It does so when the last backup failed, and when there was no good one for 36 hours. The "Storage" page always shows the last good backup, and how much space Face takes.

To make a backup right now, on the Pi:

```sh
sudo k3s kubectl --namespace face create job --from=cronjob/backup backup-now
sudo k3s kubectl --namespace face wait job/backup-now --for=condition=complete --timeout=30m
sudo k3s kubectl --namespace face logs job/backup-now
sudo k3s kubectl --namespace face delete job backup-now
```

## Restore a backup

On your Mac, this shows the backups on the NAS:

```sh
make restore-pi PI=anna@raspberrypi.local
```

And this restores one of them:

```sh
make restore-pi PI=anna@raspberrypi.local FILE=face-nightly-2027-01-31-023000-utc.tar
```

1. Face checks the file. Nothing changes if it is damaged.
2. If there is a library on the Pi, Face says what it holds and asks. The backup replaces all names, answers and accounts. What people did in Face after the backup is lost.
3. Face is off while it restores. If something goes wrong, the old library stays as it was.
4. Everyone has to log in again. The first account has the password from when the backup was made. Looking without a login is off.

**No photo on the NAS is deleted.** Uploads from after the backup are still in the library and are scanned again. Only the owner can delete them, because Face no longer knows who uploaded them. A photo that someone deleted after the backup is listed again, but its file is gone.

**Previews** that are missing are made again from the photos on the NAS. With many photos, that can take hours. Until then, their pictures are empty. Names, answers and faces do not change. If the original is gone too, there will be no preview.

**After the SSD has failed,** set up the new one with the steps 2, 3 and 5 above, but do not create an account. Then restore the latest backup.

## Memory

| Part | At most | Enough for |
|---|---|---|
| Server | 1920 MiB | An upload or a photo in the viewer with about 50 megapixels, and one to search with of the same size, all at the same time |
| Scanner | 1376 MiB | A photo with about 100 megapixels, or a movie in 4K with HDR and a photo with 18 at the same time |
| Database | 512 MiB | The whole library |

Together that is 3.99 GB. For a few minutes each morning, the backup takes up to 384 MiB more. A larger photo is skipped or refused, and nothing else stops. On a Pi with 16 GB you can allow more. Add this to the `patches` in `mine/kustomization.yaml`:

```yaml
  - target: { kind: Deployment, name: scanner }
    patch: |
      - op: replace
        path: /spec/template/spec/containers/0/resources/limits/memory
        value: 3Gi
```

## Network rules

k3s refuses every connection that Face does not need. The scanner, the backup and the database reach nothing outside, and the server only iam. The scanner does not start before it is really cut off. If `make deploy` says that it is not:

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

## Take Face away again

```sh
make cleanup PI=anna@raspberrypi.local
```

It says what the library holds, and asks before it deletes anything. Then Face is gone from k3s, with its accounts, names and answers, and `make deploy` starts from the beginning.

- **What stays:** everything on the NAS, with the daily backups. Also the folders that `face-nas` has connected, and all other things in your k3s.
- **The HTTPS certificate:** it asks whether to delete it too. Press Enter to keep it, and the next `make deploy` uses it again. Let's Encrypt gives only 5 certificates in a week for the same address, so each new start without the old one brings you closer to having none. To delete it later, run `make cleanup` again.
- **The files of the old library** stay on the SSD, and it says where. Delete them by hand once you are sure.
- **To get the library back,** run `make deploy`, create no account, and restore a backup from the NAS.

## Looking into it

On the Pi:

```sh
sudo k3s kubectl --namespace face get pods
sudo k3s kubectl --namespace face logs deployment/server
sudo k3s kubectl --namespace face logs deployment/scanner
sudo k3s kubectl --namespace face logs --selector app=backup
```
