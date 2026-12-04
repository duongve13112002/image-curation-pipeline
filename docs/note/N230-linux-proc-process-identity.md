# N230: Linux process identity from `/proc`: `starttime` ticks plus `boot_id`

Used by T-AF-13 (audit finding F-058 class, review finding F1): the recorded identity of a child process on Linux is `linux:<boot_id>:<starttime ticks>`; Windows keeps the numeric creation time. Pages read by the PM's web-fetch agent on 2026-12-04 (man7.org, Linux man-pages project).

| Claim | Source | Class |
|---|---|---|
| `/proc/<pid>/stat` field 22 `starttime` is the time the process started after system boot, in clock ticks since Linux 2.6 | https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html | documented |
| Field 2 `comm` is the executable name in parentheses, truncated to 15 characters; splitting the line on the last `)` is the parser's own choice | same page | documented (format); assumption (parsing rule) |
| `/proc/sys/kernel/random/boot_id` is a random string generated once (stable across reads) | https://man7.org/linux/man-pages/man4/random.4.html | documented |
| `boot_id` is new on every boot | not stated in those words on the page | assumption |
| `/proc/stat` `btime` is boot time in seconds since the Epoch; its stability across clock adjustments is not stated | https://man7.org/linux/man-pages/man5/proc_stat.5.html | documented (meaning); undocumented (stability) |

Consequences in code: identity uses raw `starttime` ticks plus `boot_id`, never `btime + starttime/CLK_TCK`; a missing or unreadable `boot_id` or `stat`, a legacy float record or a malformed record refuses recovery (fail closed, the message names the PID and the record path); there is no tolerance window. Native Linux execution of these paths is covered by CI (`ubuntu-latest`); the agent machine is Windows.
