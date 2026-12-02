pragma Singleton
import QtQml

QtObject {
    enum Error { Success, Unknown, FileNotFound, PermissionDenied, NotAFile }
}
