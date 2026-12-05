// SPDX-License-Identifier: MIT
pragma Singleton
import QtQml

QtObject {
    enum State { Error, Unlinked, Init, Negotiating, Allocating, Paused, Active }
}
