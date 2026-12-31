# Prepare the Synology NAS for Face

For DSM 7.4. It takes about 20 minutes, and you need an administrator account of the NAS. After that, `docs/PI.md` explains the Raspberry Pi.

Face connects over SMB, the way Macs and Windows computers do, as a user of its own:

| Folder | Rights of the user `face` | What for |
|---|---|---|
| Your photo folders | **Read only** | Face finds people in these photos, and never changes them |
| `face-uploads` | Read/Write | Photos that someone adds on Face's website |
| `face-backups` | Read/Write | The nightly backup of names, answers and accounts |

`192.0.2.10` is an example. Use the address of your NAS. Some words in DSM may differ a little from this guide.

## 1. Give the NAS a fixed address

In your router, give the NAS an address that never changes. Do the same for the Pi. Write both down.

## 2. Turn on SMB

1. Open **Control Panel > File Services > SMB**.
2. Turn on **Enable SMB service**.
3. Open **Advanced Settings** and check these:

| Setting | Value | Why |
|---|---|---|
| Maximum SMB protocol | SMB3 | Encryption needs it |
| Minimum SMB protocol | SMB2, or higher | SMB1 is not safe |
| Transport encryption mode | **Client defined** | The Pi asks for encryption, and older devices still work |

Do not choose "Force" for the encryption, unless all devices in your home can do SMB3.

## 3. Make the two folders for Face

Open **Control Panel > Shared Folder > Create**, and do this twice:

| | First folder | Second folder |
|---|---|---|
| Name | `face-uploads` | `face-backups` |
| Recycle bin | Off | Off |
| Protect with WriteOnce | No | No |
| Quota | None | None |

- **Why no recycle bin:** a photo that someone deletes in Face should really be gone. Old backups hold names and face data, and should go too.
- **Snapshots** of these folders also keep deleted files, until the snapshots are deleted.
- When DSM asks for user permissions, give nobody new access yet. That comes in the next steps.

## 4. Make the user

Open **Control Panel > User & Group > User > Create**:

1. **Name:** `face`. **Password:** a new one with 20 or more letters and digits, which you use nowhere else. Leave out spaces, commas and quotation marks. Save it in your password manager. You type it in on the Pi later.
2. **Groups:** only `users`, which DSM chooses by itself. **Never `administrators`.**
3. **Shared folders:**
   - `face-uploads` and `face-backups`: **Read/Write**
   - each shared folder with photos that Face may read completely: **Read only**
   - all others: **No access**
   - For only a part of a shared folder, such as `homes`, see step 5. Do not choose "No access" for that one, because it beats everything else.
4. **Quota:** none.
5. **Applications:** **SMB: Allow**. All others: **Deny**, also DSM, File Station, FTP, rsync and Synology Photos.
6. **Speed limit:** none.

If passwords expire on your NAS, turn that off for this user. Otherwise Face loses the NAS on that day.

### Look at the "Preview" column

It shows what really counts. **When a user and a group have different rights, DSM takes "No access" first, then "Read/Write", and "Read only" last.** So if the group `users` may write to your photos, `face` may too, although you chose "Read only".

If the preview for a photo folder says "Read/Write":

1. Open **Control Panel > User & Group > Group > users > Edit > Permissions**.
2. Before you take the right away from the group, give "Read/Write" to each person in your family who needs it, under their own user. **Otherwise they can no longer change these photos.**
3. Then remove the group's right for that folder, and look at the preview for `face` again.

The Pi connects the photos read-only in any case. This is a second lock on the same door, so you can also leave it as it is if changing the group is too much trouble.

## 5. Only a folder inside a shared folder

Such as `homes/anna/Photos`, where Synology Photos keeps the photos of the user `anna`. Skip this step if all your photos are in shared folders of their own.

**Do not give `face` rights for the whole of `homes`.** It holds the private files of everyone.

1. Log in to DSM as an administrator and open **File Station**.
2. Go to `homes/anna`, click `Photos` with the right button, and choose **Properties > Permission**.
3. Choose **Create**, and fill in:
   - User or group: `face`
   - Type: **Allow**
   - Apply to: **All**, so this folder, its subfolders and files
   - Permission: everything under **Read**, and nothing under Write or Administration
4. Save. **Do not change or delete the other entries,** because Anna needs them.
5. Check it: in the same window, choose **Advanced options > Permission Inspector** and the user `face`. It should show only the rights to read.
6. Do the same on `homes/anna` itself, and look what `face` may do there. It should be **Traverse folders** and nothing else, which DSM normally gives to everyone.
   - If it is missing, create an entry for `face` there: Allow, Apply to **This folder** only, and only **Traverse folders/Execute files**.

Repeat this for each person whose photos Face should show. Ask them first: **everyone who can log in to Face sees all of these photos.**

## 6. Keep others away from the backups

`face-backups` holds the names and faces of your family, and it is not encrypted.

In **Control Panel > Shared Folder > face-backups > Edit > Permissions**, only `face` and your own administrator should have access. Look at the groups there too: `users` should have none.

Do the same for `face-uploads`, unless your family should see the uploads outside Face as well.

## 7. If the firewall of the NAS is on

Look in **Control Panel > Security > Firewall**. If it is on, allow **SMB (port 445)** from the address of the Pi and from your Mac. SMB must never be reachable from the internet, so do not forward this port in your router.

## 8. Try it out from your Mac

This shows mistakes now, before the Pi is part of it.

1. In the Finder, eject the NAS if it is connected already. Otherwise your Mac goes on using your own user.
2. Choose **Go > Connect to Server**, and type `smb://face@192.0.2.10`. For a folder inside a shared folder, type all of it: `smb://face@192.0.2.10/homes/anna/Photos`.
3. Log in as `face`. Do not let the Mac save the password.

| Try this | What should happen |
|---|---|
| Look at the list of folders | Only those you chose. `homes` may be there too, but no private files can be opened. |
| Open a photo | It opens |
| Make a new folder among the photos | **Refused** |
| Make a new folder in `face-uploads`, and delete it | Works |
| The same in `face-backups` | Works |

Eject the NAS again afterwards.

If you could make a folder among the photos, delete it and look at the "Preview" column in step 4 again.

## 9. Write this down for the Pi

- the address of the NAS, such as `192.0.2.10`
- each photo folder with its full name, such as `photo` or `homes/anna/Photos`. Upper and lower case count.
- the password of `face`, only in your password manager. It never belongs into this repo, a chat or an email.

## If something does not work

| Problem | Look at |
|---|---|
| The login is refused | Is SMB allowed for `face` in step 4? Is the password right? |
| It worked, and now it does not | Control Panel > Security > Protection: is the address of the Pi or Mac on the block list? |
| A folder is missing | "Preview" for this user in step 4, or the Permission Inspector in step 5 |
| `photo` cannot be changed in Control Panel | If Synology Photos uses it as the "Shared Space", its rights may be set in Synology Photos |

## The NAS needs a backup too

Face backs up only its own database, and does that on this same NAS. If the NAS breaks, the photos and those backups are gone together. So copy the photos, `face-uploads` and `face-backups` to another disk or place, for example with Synology's Hyper Backup.

## What this guide is based on

Synology's help for DSM 7 and its user's guide for DSM 7.4: which right wins, the "Preview" column, the SMB settings, and the rights in File Station. It has not been tried on a NAS with DSM 7.4 yet. Step 5 is the least certain part, so step 8 matters most there.
