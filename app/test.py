calls = 0

def get_number():
    global calls
    calls += 1
    print("get_number ran, count =", calls)
    return 5

def show(x=get_number()):
    print("x =", x)

print("about to call show")
show()
show()
print("total get_number calls:", calls)