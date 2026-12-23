from django.urls import path

from board import views

app_name = "board"
urlpatterns = [
    path("<slug:slug>/kanban/", views.board, name="board"),
    path("<slug:slug>/kanban/neu", views.card_edit, name="create"),
    path("<slug:slug>/kanban/schnell", views.quick_add, name="quick"),
    path("<slug:slug>/kanban/grenze", views.set_limit, name="limit"),
    path("<slug:slug>/kanban/<int:pk>/kommentar", views.comment_add, name="comment"),
    path("<slug:slug>/kanban/<int:pk>/kommentar/<int:comment>/loeschen", views.comment_delete, name="comment_delete"),
    path("<slug:slug>/kanban/<int:pk>/", views.card_edit, name="edit"),
    path("<slug:slug>/kanban/<int:pk>/verschieben", views.move, name="move"),
    path("<slug:slug>/kanban/<int:pk>/loeschen", views.card_delete, name="delete"),
]
