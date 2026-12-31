// Encrypt mathfun/data/hub.json into mathfun/data/hub.enc (AES-256-GCM) so the
// public repository holds only ciphertext. The key travels in the page's
// link fragment (#k=...), which browsers never send to the server.
//
// Usage:  MF_KEY=<key from your link> node mathfun/encrypt.mjs   # re-encrypt, same link
//         node mathfun/encrypt.mjs                                # new key, new link
//         MF_KEY=<key> node mathfun/encrypt.mjs --decrypt         # restore hub.json and people.txt
import { readFileSync, writeFileSync } from 'node:fs';
import { webcrypto as crypto } from 'node:crypto';

const dir = new URL('./data/', import.meta.url);
if (process.argv.includes('--decrypt')) {
    const enc = JSON.parse(readFileSync(new URL('hub.enc', dir), 'utf8'));
    const key = await crypto.subtle.importKey('raw', Buffer.from(process.env.MF_KEY, 'base64url'), 'AES-GCM', false, ['decrypt']);
    const plain = Buffer.from(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: Buffer.from(enc.iv, 'base64') }, key, Buffer.from(enc.data, 'base64')));
    writeFileSync(new URL('hub.json', dir), plain);
    writeFileSync(new URL('../people.txt', dir), JSON.parse(plain).source);
    console.log('wrote mathfun/data/hub.json and mathfun/people.txt');
    process.exit(0);
}
const plain = readFileSync(new URL('hub.json', dir));
const raw = process.env.MF_KEY ? Buffer.from(process.env.MF_KEY, 'base64url') : crypto.getRandomValues(new Uint8Array(32));
const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
const iv = crypto.getRandomValues(new Uint8Array(12));
const data = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, plain));
writeFileSync(new URL('hub.enc', dir), JSON.stringify({
    iv: Buffer.from(iv).toString('base64'), data: Buffer.from(data).toString('base64'),
}));
console.log('wrote mathfun/data/hub.enc');
console.log('link: https://vasilyevivan.github.io/web-page/mathfun/#k=' + Buffer.from(raw).toString('base64url'));
