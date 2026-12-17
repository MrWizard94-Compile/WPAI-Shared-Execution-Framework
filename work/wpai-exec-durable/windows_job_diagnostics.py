"""Read-only native Job Object telemetry and independent launch calibration.

Qualification diagnostics only. No modification of package or receipt gates.
Do not infer actual execution count from cumulative association attempts.
"""
import ctypes as c
from ctypes import wintypes as w
import json
import subprocess
from contextlib import contextmanager
from unittest.mock import patch


class Accounting(c.Structure):
    _fields_=[("TotalUserTime",c.c_longlong),("TotalKernelTime",c.c_longlong),
        ("ThisPeriodTotalUserTime",c.c_longlong),("ThisPeriodTotalKernelTime",c.c_longlong),
        ("TotalPageFaultCount",w.DWORD),("TotalProcesses",w.DWORD),
        ("ActiveProcesses",w.DWORD),("TotalTerminatedProcesses",w.DWORD)]


class ProcessIds(c.Structure):
    _fields_=[("NumberOfAssignedProcesses",w.DWORD),("NumberOfProcessIdsInList",w.DWORD),
              ("ProcessIdList",c.c_size_t*128)]


def native_functions():
    k=c.WinDLL("kernel32",use_last_error=True)
    def bind(name,args,result):
        fn=getattr(k,name)
        fn.argtypes=args
        fn.restype=result
        return fn
    return (bind("QueryInformationJobObject",[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)],w.BOOL),
            bind("GetProcessId",[w.HANDLE],w.DWORD),
            bind("WaitForSingleObject",[w.HANDLE,w.DWORD],w.DWORD),
            bind("IsProcessInJob",[w.HANDLE,w.HANDLE,c.POINTER(w.BOOL)],w.BOOL),
            bind("ResumeThread",[w.HANDLE],w.DWORD))


def identify_member(job,pid):
    """Read the image through a held process handle; never trust PID alone."""
    k=c.WinDLL("kernel32",use_last_error=True)
    def bind(name,args,result):
        fn=getattr(k,name)
        fn.argtypes=args
        fn.restype=result
        return fn
    open_process=bind("OpenProcess",[w.DWORD,w.BOOL,w.DWORD],w.HANDLE)
    close=bind("CloseHandle",[w.HANDLE],w.BOOL)
    image=bind("QueryFullProcessImageNameW",[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)],w.BOOL)
    _,get_pid,wait,member,_=native_functions()
    handle=open_process(0x00101000,False,pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    if not handle:
        return {"pid":pid,"open_error":c.get_last_error()}
    try:
        in_job=w.BOOL()
        if not member(handle,job,c.byref(in_job)):
            return {"pid":pid,"membership_error":c.get_last_error()}
        record={"pid":pid,"handle_pid":int(get_pid(handle)),"in_job":bool(in_job.value),
                "wait_status":int(wait(handle,0))}
        if record["handle_pid"]!=pid or not record["in_job"]:
            return record
        size=w.DWORD(32768)
        buffer=c.create_unicode_buffer(size.value)
        if image(handle,0,buffer,c.byref(size)):
            record["image"]=buffer.value
        else:
            record["image_error"]=c.get_last_error()
        return record
    finally:
        close(handle)


def snapshot(job,phase,root_handle=None):
    query,pid,wait,member,_=native_functions()
    a=Accounting()
    n=w.DWORD()
    if not query(job,1,c.byref(a),c.sizeof(a),c.byref(n)):
        raise OSError(c.get_last_error(),"QueryInformationJobObject accounting")
    p=ProcessIds()
    m=w.DWORD()
    if not query(job,3,c.byref(p),c.sizeof(p),c.byref(m)):
        raise OSError(c.get_last_error(),"QueryInformationJobObject process IDs")
    count=int(p.NumberOfProcessIdsInList)
    if count>128 or count!=int(p.NumberOfAssignedProcesses):
        raise AssertionError("Incomplete native PID list")
    record={"phase":phase,"accounting_size":c.sizeof(a),"accounting_return_length":int(n.value),
            "total":int(a.TotalProcesses),"active":int(a.ActiveProcesses),
            "limit_terminated":int(a.TotalTerminatedProcesses),
            "assigned":int(p.NumberOfAssignedProcesses),"pids":list(p.ProcessIdList[:count])}
    if root_handle is not None:
        in_job=w.BOOL()
        if not member(root_handle,job,c.byref(in_job)):
            raise OSError(c.get_last_error(),"IsProcessInJob")
        record.update(root_pid=int(pid(root_handle)),root_in_job=bool(in_job.value),
                      root_wait_status=int(wait(root_handle,0)))
        if any(p!=record["root_pid"] for p in record["pids"]):
            record["other_members"]=[identify_member(job,p) for p in record["pids"] if p!=record["root_pid"]]
    return record


def emit(tag,record):
    print(tag+" "+json.dumps(record,sort_keys=True),flush=True)


@contextmanager
def trace_backend(backend,label):
    """Observe the unchanged packaged backend, including pre-resume counters."""
    original=backend._WindowsJobGuard
    traces=[]
    class TracedGuard(original):
        root_handle=None

        def observe(self,phase):
            if len(traces)>=64:
                return
            try:
                row=snapshot(self._require_handle(),phase,self.root_handle)
            except (OSError,ValueError,AssertionError) as exc:
                row={"phase":phase,"diagnostic_error":str(exc)}
            if traces and all(traces[-1].get(k)==v for k,v in row.items() if k!="phase") and phase=="backend_accounting":
                return
            traces.append(row)

        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.observe("job_created")

        def assign(self,proc_handle):
            self.root_handle=proc_handle
            self.observe("before_assign")
            super().assign(proc_handle)
            self.observe("after_assign_before_resume")

        def active_and_total(self):
            value=super().active_and_total()
            self.observe("backend_accounting")
            return value

        def terminate(self,*args,**kwargs):
            self.observe("before_terminate")
            value=super().terminate(*args,**kwargs)
            self.observe("after_terminate")
            return value

        def close(self):
            if self.handle is not None:
                self.observe("before_close")
            return super().close()

    try:
        with patch.object(backend,"_WindowsJobGuard",TracedGuard):
            yield
    finally:
        emit("WINDOWS_JOB_LIFECYCLE_TRACE",{"case":label,"samples":traces})


def calibrate(backend,executable,directory,env):
    """Independent suspended CreateProcess/ResumeThread calibration.
    
    Use the same native binary in no-op mode, and explicitly test a rejected
    second association while the first root is suspended. Keep both process
    handles until the post-exit accounting snapshots have been taken.
    """
    import _winapi
    _,_,wait,_,resume=native_functions()
    def launch():
        return _winapi.CreateProcess(str(executable),
            subprocess.list2cmdline([str(executable),"--probe-noop"]),
            None,None,False,0x00000004|subprocess.CREATE_NO_WINDOW,
            dict(env),str(directory),subprocess.STARTUPINFO())

    for mode in ("one_root","denied_second_association"):
        job=backend._WindowsJobGuard(max_active_processes=1,max_job_memory_bytes=128*1024**2)
        handles=[]
        rows=[]
        root=None
        try:
            rows.append(snapshot(job.handle,"job_created"))
            root,thread,pid,tid=launch()
            handles.append((root,thread))
            rows.append(snapshot(job.handle,"before_assign",root))
            job.assign(root)
            rows.append(snapshot(job.handle,"after_assign_before_resume",root))
            if mode=="denied_second_association":
                second,second_thread,_,_=launch()
                handles.append((second,second_thread))
                try:
                    job.assign(second)
                except OSError as exc:
                    rows.append({"phase":"second_assignment_refused","error":str(exc)})
                else:
                    raise AssertionError("Second association unexpectedly allowed")
                if wait(second,2000)!=0:
                    _winapi.TerminateProcess(second,124)
                    if wait(second,2000)!=0:
                        raise AssertionError("Refused process did not retire")
                rows.append(snapshot(job.handle,"after_refused_association",root))
                _winapi.CloseHandle(second_thread)
                _winapi.CloseHandle(second)
                handles.pop()
                rows.append(snapshot(job.handle,"after_refused_handles_closed",root))
            if resume(thread)==0xffffffff:
                raise OSError(c.get_last_error(),"ResumeThread")
            rows.append(snapshot(job.handle,"after_resume",root))
            if wait(root,5000)!=0:
                raise AssertionError("Calibration root did not signal")
            if _winapi.GetExitCodeProcess(root)!=0:
                raise AssertionError("Calibration no-op exit was not zero")
            rows.append(snapshot(job.handle,"root_signaled",root))
            empty_with_handle=job.wait_empty(1)
            rows.append(snapshot(job.handle,"before_root_handle_close",root))
            _winapi.CloseHandle(thread)
            _winapi.CloseHandle(root)
            handles.pop()
            empty_after_close=job.wait_empty(1)
            rows.append(snapshot(job.handle,"after_root_handle_close"))
            rows.append({"phase":"empty_checks","with_handle":empty_with_handle,
                         "after_close":empty_after_close})
            if not empty_after_close:
                raise AssertionError("Calibration job did not become empty")
        finally:
            emit("WINDOWS_JOB_CALIBRATION",{"mode":mode,"samples":rows})
            for process,thread in handles:
                try:
                    if wait(process,0)!=0:
                        _winapi.TerminateProcess(process,124)
                        if wait(process,2000)!=0:
                            raise AssertionError("Calibration process cleanup failed")
                finally:
                    _winapi.CloseHandle(thread)
                    _winapi.CloseHandle(process)
            job.close()
