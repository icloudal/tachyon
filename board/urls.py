from django.urls import path

from board import views

app_name = "board"
urlpatterns = [
    path("<slug:slug>/kanban/", views.board, name="board"),
    path("<slug:slug>/kanban/new", views.card_edit, name="create"),
    path("<slug:slug>/kanban/quick", views.quick_add, name="quick"),
    path("<slug:slug>/kanban/limit", views.set_limit, name="limit"),
    path("<slug:slug>/kanban/<int:pk>/comment", views.comment_add, name="comment"),
    path("<slug:slug>/kanban/<int:pk>/comment/<int:comment>/delete", views.comment_delete, name="comment_delete"),
    path("<slug:slug>/kanban/<int:pk>/", views.card_edit, name="edit"),
    path("<slug:slug>/kanban/<int:pk>/move", views.move, name="move"),
    path("<slug:slug>/kanban/<int:pk>/delete", views.card_delete, name="delete"),
]
