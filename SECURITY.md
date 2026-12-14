# Security policy

## Reporting a vulnerability

Use GitHub private vulnerability reporting once it is available on the public repository. Until then, contact the maintainer through an established private channel. Share the affected version, a synthetic reproducer, and the observed behavior. Keep credentials, private data, and real exported files out of issues and pull requests.

## Input boundary

The library reads caller-selected local files and keeps observations in memory. Use a file whose source you can confirm. The XLSX parser applies archive, XML, row, and column limits. The CSV parser applies byte, row, and column limits. Applications accepting files from unknown users should also enforce process-level memory and time limits.

A digest identifies file bytes. Authentication of source documents and independent approval of financial metrics belong to the caller.

## Supported versions

The initial 0.1 release is in preparation. Supported versions and security contact details will be confirmed at publication.
