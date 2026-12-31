# Caracal Share

A small container for Caracal's right-click → **Share link…**: Caracal uploads a file, you send
the link, the other person downloads it (once, or as often as you allow), and the copy is deleted. No accounts and no web
interface.

## Set up

1. Start the container. Only the storage path (left of `:/data`) may need changing; it's a plain
   bind mount, and shared files wait there until they're downloaded or expire.

   ```yaml
   services:
     caracal-share:
       image: ghcr.io/samschultzponsys/caracal-share:latest
       container_name: caracal-share
       restart: unless-stopped
       ports:
         - "8090:8080"
       volumes:
         - /mnt/user/appdata/caracal-share:/data
   ```

2. Point a domain (say `share.example.com`) at port 8090 through your HTTPS reverse proxy. Don't
   put a login page in front of it: the links have to open for anyone.
3. In Caracal: **Preferences → Sharing**, enter `share.example.com`, click **Connect**. Do this
   within 15 minutes of starting the container. The first Caracal to connect gets the key; after
   that nobody else can connect without it. You never have to type it, and encryption doesn't need
   it.

**Another computer** (Windows or Linux), whichever is easier:

- **With the container's log:** restart the container. Its log shows a code such as `K7QP-3M9X`.
  On the new computer enter the domain, click **Use a code…** and type it. Every start makes a new
  code that works for 15 minutes; computers that are connected already stay connected.
- **From a connected computer:** click **Allow another computer…** there, then **Connect** on the
  new one, and **Allow** when both show the same number. Nothing to type.
- **Copy code** on a connected computer gives a code that always works. Keep it like a password.

**Proxy in Docker too?** Put both on the same network and forward to `http://caracal-share:8080`.
Then `ports:` isn't needed, and nothing is open on the server itself:

```yaml
services:
  caracal-share:
    image: ghcr.io/samschultzponsys/caracal-share:latest
    container_name: caracal-share
    restart: unless-stopped
    networks:
      - customnetex
    volumes:
      - /mnt/user/appdata/caracal-share:/data

networks:
  customnetex:
    external: true
```

**"The reverse proxy can't reach the container" (HTTP 502):** the domain works, but nothing answers
behind it. Check that:

- the container is running and its log says `Caracal Share … is running`. If port 8090 is taken by
  something else, Docker doesn't start it: change the first number or leave out `ports:`;
- the proxy forwards with `http`, not `https`, to `caracal-share` port `8080` (same Docker
  network) or to the server's IP address port `8090` (not `localhost`);
- both containers really are on that network.

## Settings

None are needed. The storage limit is in Caracal: **Preferences → Sharing → Storage limit…**
(50 GB to start with). For anything else, add it under `environment:`.

| Variable | Default | |
|---|---|---|
| `MAX_GB` | | Fixes the storage limit, so it can't be changed in Caracal. 1 GB of the disk is always left free. |
| `MAX_DAYS` | 30 | Longest time a link can last |
| `SHARE_KEY` | | Use this key instead of giving one to the first Caracal. Make it long and random. |
| `OPEN_ON_START` | `false` | `true`: for 15 minutes after every start, any Caracal can connect by just clicking **Connect**, without a code. Anyone who knows the domain can use that time too, also after automatic restarts and updates; the log lists each computer that connects. |
| `PUID`, `PGID` | the folder's owner | Owner of the files in `/data` (1000 if that's root) |
| `PORT` | 8080 | Port inside the container |

## Good to know

- Links can have a password and an expiry date; change both later in Caracal. After 5 wrong
  passwords a link pauses for a minute. With `curl`, use the command Caracal gives: it asks for
  the password.
- Files are stored encrypted (AES-256), and the key is only in the link. A stolen disk or backup
  can't be read. While a file is uploaded or downloaded the server does see it, and so does a
  proxy that handles the HTTPS (Cloudflare, for example).
- Anyone who has a link can download the file, unless you give it a password.
- A browser gets a page that starts the download by itself. `curl`, `wget` and PowerShell get the
  file directly. Previews in chat apps don't use up a one-time link.
- An interrupted download can be tried again. If your proxy buffers downloads (nginx is told not
  to), the server may count one as complete once the proxy has all of it.
- Caracal uploads in 32 MB parts, or smaller if the proxy asks for it, so Cloudflare's 100 MB
  limit and nginx's small default are fine.
- **No connected computer left?** Restart the container and use the code from its log.
