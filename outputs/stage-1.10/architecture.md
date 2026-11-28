# Independent witness recovery after driver failure

```mermaid
flowchart TD
    H["Test harness · driver injection and independent validation"]
    D["Stage 1.9 driver · held checkpoint and driver journal"]
    W["Stage 1.10 witness · checkpoint and recovery journals"]
    subgraph G["Guard job"]
      C["Stage 1.8 controller"]
      O["Stage 1.6 fixture owner"]
      subgraph S["Subject job"]
        R["Stage 1.6 root and relay"]
      end
      subgraph F["Fixture job"]
        M["Stage 1.6 fixture server"]
      end
      C --> O
      C --> R
      O --> M
    end
    H -->|"TerminateProcess · exit 97"| D
    W -->|"Retained query and wait · actual signal and exit"| D
    D -->|"Stage 1.9 bootstrap"| W
    W -->|"Own guard handle · exit 124"| G
```

## Process and checkpoint boundary

The test harness starts a distinct Stage 1.9 driver process, retains one query-and-wait handle and one termination-only handle, and resumes the driver with the restricted startup handle. The driver follows the accepted startup, registration and checkpoint path. Its Stage 1.10 adapter passes a query-and-wait duplicate of its own process handle to the witness and holds at the verified checkpoint. The controller follows the accepted Stage 1.8 code unchanged. The witness and driver remain outside the synthetic jobs. The harness holds process handles only.

The witness checks the actual driver process ID and creation time against its inherited handle and confirms effective access `0x101000`, with no termination right. The harness independently derives the opaque driver identity and creation tokens from its own retained handle. Before injection it verifies those tokens in the witness journal and checks the durable Stage 1.8 checkpoint prefix. The witness also verifies actual job access of `0x04` for subject and fixture and `0x0C` for guard. All job masks exclude assignment. [Windows process access rights](https://learn.microsoft.com/en-us/windows/win32/procthread/process-security-and-access-rights) · [Windows job access rights](https://learn.microsoft.com/en-us/windows/win32/procthread/job-object-security-and-access-rights)

The Stage 1.8 prefix establishes the requested checkpoint and exact registered roles. Before release, the controller is still suspended. The in-flight case has three verified request observations while the fixture gate is held. The last case has the verified fixed response before shutdown. The harness calls `TerminateProcess` only after validating the durable witness checkpoint. It separately verifies the actual driver signal and exit 97. [TerminateProcess](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-terminateprocess)

## Recovery and evidence

The witness checks the driver handle around pipe reads in slices of at most 25 ms. During the held checkpoint, a closed controller pipe leaves it waiting for the independent process signal up to its deadline. Only a signaled driver handle and successfully queried exit code start recovery. The witness then rechecks its own and the registered synthetic process identities and active memberships. It calls `TerminateJobObject` with exit 124 through its own guard handle and verifies the final scoped job accounting and retained exits. All Windows job queries and exit observations needed for settlement must fit within eight seconds of detection. The withheld case skips the final fixture observation, retains the actual guard request and exits, and reports null accounting and unsettled recovery. [WaitForSingleObject](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject) · [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject)

The witness writes the accepted checkpoint prefix and owns a separate Stage 1.10 recovery journal. The new journal binds that prefix, the retained driver signal and exit, process identity, exact recovery clock, guard request and result, final jobs, observed exits, unavailable fixture EOF and one terminal outcome. It uses canonical bounded JSON records, monotonic time, a SHA-256 chain and durable writes.

The failed driver's journal is a separate artifact. The witness examines it after recovery and the harness examines it only after witnessing the driver's actual process signal. Both check byte length, SHA-256, file identity and read-only sharing. The write and delete probes request access without changing bytes, and the harness compares independent readings before and after the witness exits. A stable read-only inspection of an incomplete file carries an identity match during inspection and a false preservation flag. Missing files carry null attachment and false file, mutation-denial and preservation claims. In the missing-journal case the driver adapter omits only its disk writer. The witness still settles the guard. [CreateFileW sharing rules](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)

The normal control replays the accepted Stage 1.8 transaction and genuine EOF. Driver-loss cases report an unavailable transaction and unavailable fixture EOF, including when the driver-loss recovery settles. Public evidence contains sanitized results and captured timings and exit codes. Raw process IDs, handles, creation timestamps, paths and control packets remain in the disposable run. The experiment covers abrupt driver termination at the documented checkpoints. Simultaneous witness failure, abrupt host failure and native-provider operation are outside the evidence.
