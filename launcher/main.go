package main
import ("os";"os/exec";"path/filepath";"syscall";"unsafe")
func fail(s string){u:=syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW");a,_:=syscall.UTF16PtrFromString(s);b,_:=syscall.UTF16PtrFromString("Limbus Asset Archive");u.Call(0,uintptr(unsafe.Pointer(a)),uintptr(unsafe.Pointer(b)),0x10)}
func main(){p,e:=os.Executable();if e!=nil{fail(e.Error());return};d:=filepath.Dir(p);c:=exec.Command(filepath.Join(d,"python","pythonw.exe"),filepath.Join(d,"native.py"));c.Dir=d;c.SysProcAttr=&syscall.SysProcAttr{HideWindow:true};if e=c.Run();e!=nil{fail(e.Error())}}
