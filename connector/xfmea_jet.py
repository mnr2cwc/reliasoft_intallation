"""Install pinned Jackcess jars explicitly, or load them in the Python process."""
import hashlib
import os
from pathlib import Path
import sys
from urllib.request import urlopen

JARS = {
    "com/healthmarketscience/jackcess/jackcess/4.0.7/jackcess-4.0.7.jar":
        "ca9df6790d20e188709801176ef9c4f1d336d505baed670487998f7efb3c6497",
    "org/apache/commons/commons-lang3/3.18.0/commons-lang3-3.18.0.jar":
        "4eeeae8d20c078abb64b015ec158add383ac581571cddc45c68f0c9ae0230720",
    "commons-logging/commons-logging/1.3.5/commons-logging-1.3.5.jar":
        "6d7a744e4027649fbb50895df9497d109f98c766a637062fe8d2eabbb3140ba4",
}


def classpath(install=False):
    root = Path(os.environ.get("XFMEA_JARS", Path(sys.prefix) / "xfmea-jars"))
    paths = []
    for resource, expected in JARS.items():
        path = root / Path(resource).name
        if install and not path.exists():
            root.mkdir(parents=True, exist_ok=True)
            with urlopen("https://repo.maven.apache.org/maven2/" + resource, timeout=30) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != expected:
                raise RuntimeError(f"Bad download for {path.name}")
            with path.open("xb") as target:
                target.write(data)
        if not path.exists():
            raise FileNotFoundError(f"Missing {path}. Run python xfmea_jet.py first.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Unexpected library content at {path}")
        paths.append(str(path.absolute()))
    return paths


def open_jet(path, *, readonly):
    import jdk4py
    import jpype

    if not jpype.isJVMStarted():
        library = {"win32": "jvm.dll", "darwin": "libjvm.dylib"}.get(sys.platform, "libjvm.so")
        jvm = next(jdk4py.JAVA_HOME.rglob(library))
        jpype.startJVM(str(jvm), classpath=classpath(), convertStrings=True)
    builder = jpype.JClass("com.healthmarketscience.jackcess.DatabaseBuilder")
    return builder(jpype.java.io.File(str(path))).setReadOnly(readonly).open()


if __name__ == "__main__":
    print(*classpath(install=True), sep="\n")
