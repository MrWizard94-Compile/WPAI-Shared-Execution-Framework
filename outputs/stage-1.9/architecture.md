# Driver recovery after witness loss

```mermaid
flowchart TD
    T["Test harness · owns disposable scratch and independently validates both files"]
    D["Driver · checkpoint, fault injection and fallback journal"]
    W["Independent witness · exclusive witness journal"]
    subgraph G["Guard job"]
      C["Stage 1.8 execution controller"]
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
    T --> D
    D -->|"Retained process query and wait"| W
    W -->|"Readiness and registrations before fault"| D
    C <-->|"Accepted control channel"| W
    D -->|"Query subject and fixture, query and terminate guard"| G
```

## Windows process and handle boundary

The driver and witness run outside the guard, subject and fixture jobs. The controller enters the guard suspended. The accepted controller, witness implementation and actor transport remain byte-identical to Stage 1.8.1. A small Stage 1.9 witness bootstrap forwards its already-durable role registrations over the existing status pipe. The driver uses each report to open a local noninheritable handle, compare the actual creation identity and query exact memberships. The raw packets stay inside the disposable run.

Bootstrap uses full-access handles to create the jobs, perform the initial assignment and lower the controller token. It closes those master handles and the full-access startup process and thread handles before either process is resumed. The driver verifies actual access with `NtQueryObject` and records the resulting masks. The guard mask is `0x0C` (query and terminate). The subject and fixture masks are `0x04` (query). None carries assignment rights. Observation handles carry `0x101000` (query limited and synchronize). The distinct witness injection handle carries `0x01` (terminate). Startup threads use the measured limited mask `0x1002` and close on resume. [Job object rights](https://learn.microsoft.com/en-us/windows/win32/procthread/job-object-security-and-access-rights) · [DuplicateHandle](https://learn.microsoft.com/en-us/windows/win32/api/handleapi/nf-handleapi-duplicatehandle).

The driver holds a duplicate of the controller acknowledgment endpoint with effective access zero. It keeps the controller waiting at the already-armed checkpoint during witness termination and has no authority to write an acknowledgment. After the witness dies, the driver independently confirms that all registered guard processes remain live and checks their job memberships before terminating the guard.

## Fault and preservation sequence

1. The driver matches the checkpoint snapshot to the accepted witness prefix and queries the live jobs. The before-release variant holds the controller suspended. The in-flight variant has three verified request observations and a held fixture gate. The response variant has the complete fixed response and no shutdown observations.
2. The driver calls `TerminateProcess` with exit 94 and independently queries the retained witness signal and exit. During readiness and checkpoint waits it also polls the witness process handle and bounds the status wait. A closed status channel alone cannot establish termination.
3. The recovery clock begins at the independent signal observation. The driver calls `TerminateJobObject` with exit 126 through its own guard handle. It requires zero active counts, empty membership, exact registered totals and retained process exits for settlement. A withheld fixture observation leaves final accounting null and records an unsettled recovery. [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject).
4. The driver compares the exact pre-injection witness bytes and file identity with a read-only descriptor opened after death. That descriptor denies write and delete sharing. Kernel probes verify that write and delete opens fail. The driver checks the same descriptor and a fresh read-only open again after recovery. A separate outer test harness removes its disposable scratch after reading both journals. [CreateFileW sharing rules](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew).

## Witness exit before journal creation

The separate `pre_journal_loss` case starts the same suspended controller and resumes the witness adapter through its restricted startup handle. The adapter exits with code 95 before calling the accepted witness entry point. The driver observes the exit on its retained handle, verifies live guard membership while the controller is still suspended, and uses the normal restricted guard recovery path. This case emits neither checkpoint evidence nor a witness termination request.

The driver checks that the journal path is absent after death and after recovery. Both attachment snapshots are null, and the file-identity, mutation-denial and preservation flags are false. A present journal requires a usable file identity, matching raw bytes and a read-only descriptor that denies write and delete sharing. The validator checks those claims against the actual attachment bytes and distinguishes absence from present but incomplete or malformed evidence. The fallback outcome and fixture EOF remain unavailable even when the driver proves that recovery settled.

## Evidence contract

The driver alone creates and holds the fallback writer. The `wpai.benchmark.driver-witness-loss-fallback.v1` format uses bounded canonical JSON, a unique run identifier, contiguous sequence numbers, monotonic timestamps, a SHA-256 chain and durable writes. Its validator requires independent signal and exit evidence before recovery, binds the recovery clock to detection, checks guard termination and accounts for every retained process and job. The witness prefix is evaluated by the frozen Stage 1.8.1 causal parser and bound to the driver journal by byte length and digest. A second process validates the two files after the driver exits.

Every fault ends with `outcome: unavailable` and fixture EOF unavailable. The separate recovery field distinguishes verified settlement from missing proof. The normal control uses the frozen Stage 1.8 driver and verifies genuine fixture EOF. Public evidence contains normalized results and a Windows reference sample of actual exit codes, recovery durations and witness fingerprints. Raw process IDs, handles, creation timestamps, paths and control packets stay private.

The measured scenarios cover witness-process failure and a controlled observation gap. Driver failure, loss of the operating system, machine power loss and native-provider operation remain outside the experiment.
