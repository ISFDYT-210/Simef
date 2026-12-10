import logging
import ipaddress
import re
import unicodedata
from collections import defaultdict
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.views import LoginView, LogoutView
from .models import *
from .forms import *
from . import correlativas
from .constancia_pdf import generar_constancia_pdf
from django.views.generic import CreateView,TemplateView,ListView,UpdateView,DeleteView,FormView
from django.contrib.auth import *
from django.contrib import messages
from django.db.models import Q,Prefetch,OuterRef,F,Count
from django import forms
from datetime import datetime, timedelta
from django.http import Http404, HttpResponse, JsonResponse, HttpResponseRedirect
import csv
from django.contrib.auth.models import User
from django.urls import reverse, reverse_lazy
from django.core.paginator import *
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.contrib.auth.views import PasswordResetDoneView, PasswordResetConfirmView, PasswordResetCompleteView
from django.views.decorators.csrf import csrf_protect
from math import *
from json import *
from django.template import loader
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.http import HttpResponse
from io import BytesIO

from django.utils import timezone
from datetime import datetime

from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt

from django.contrib.auth.views import PasswordChangeView
from django.contrib import messages
from django.shortcuts import render, redirect

# Agregar estos imports específicos para el primer login
from django.contrib.auth.forms import SetPasswordForm, PasswordResetForm  # ← Nuevo
from django.contrib.auth import update_session_auth_hash

#from weasyprint import HTML, CSS
from django.utils.timezone import now
from django.template.loader import render_to_string
from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.utils.timezone import now
from io import BytesIO
from .models import Usuario, usuarios_materia, Materia, Carrera

from django.http import HttpResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.pdfgen import canvas

import io
from django.utils.timezone import now
from .permissions import capacidad_requerida, rol_requerido, CapacidadRequeridaMixin
from .audit import registrar_auditoria
from . import bajas
from . import carga_masiva
from .hashers import HASHER_PROVISORIO

logger = logging.getLogger(__name__)

# ... aquí van tus otros imports existentes

class HomePageView(TemplateView):
    template_name = 'index.html'
    model=Usuario

    def get(self, request):
        return  render(request, 'index.html')
    

class CustomLoginView(LoginView):
    def form_valid(self, form):
        # Checkbox name="recordarme" con value="recordarme" en login.html:320.
        # Cuando está marcado, request.POST.get('recordarme') devuelve 'recordarme' (truthy);
        # cuando está desmarcado, el key no está presente y devuelve None (falsy).
        # set_expiry(1209600) -> 14 dias; set_expiry(0) -> expira al cerrar el navegador.
        remember = self.request.POST.get('recordarme')
        if remember:
            self.request.session.set_expiry(1209600)
        else:
            self.request.session.set_expiry(0)

        # Un login exitoso reinicia el bloqueo progresivo (ver
        # duracion_bloqueo_login en models.py): el próximo bloqueo, si lo
        # hay, vuelve a arrancar en 10 minutos en vez de seguir escalando.
        usuario = form.get_user()
        if usuario.nivel_bloqueo_login or usuario.bloqueado_login_hasta:
            usuario.nivel_bloqueo_login = 0
            usuario.bloqueado_login_hasta = None
            usuario.save(update_fields=['nivel_bloqueo_login', 'bloqueado_login_hasta'])

        return super().form_valid(form)

       
class CustomLogoutView(LogoutView):
    # Desde Django 5.0, LogoutView solo acepta POST: un link GET para cerrar
    # sesion responde 405. Todos los botones de "Cerrar sesion" son formularios.
    def post(self, request, *args, **kwargs):
        logout(request)
        messages.success(request, 'Su sesión se ha cerrado correctamente.')
        return redirect("/")



class registerView(CapacidadRequeridaMixin, CreateView):
    capacidades_requeridas = ('gestionar_usuarios',)
    model = Usuario
    form_class = registri_user_form

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['roles_permitidos'] = self.request.user.roles_que_puede_gestionar()
        return kwargs

    def form_valid(self, form):
        usuario_dni = form.cleaned_data.get('dni')
        password_generado = form.password_generado

        form.instance.first_login = True
        form.save()  # guarda el usuario, asigna carrera y (si puede) manda el mail

        messages.success(
            self.request,
            f'Usuario con DNI {usuario_dni} creado correctamente. Contraseña: {password_generado}'
        )
        registrar_auditoria(self.request, f'Creó el usuario con DNI {usuario_dni}', 'Usuario', form.instance.pk)
        return redirect('/user_list')
    

   
       
class editUser(UpdateView):
    model = Usuario
    form_class = profile_students_form
    template_name = 'registration/edit_profile.html'
    success_url = '/user_list/'  # Cambiar a lista de usuarios
    
    def dispatch(self, request, *args, **kwargs):
        self.es_perfil_propio = str(request.user.pk) == str(kwargs.get('pk'))
        if not self.es_perfil_propio:
            # Solo se gestiona a quien está por debajo en el rango
            objeto = get_object_or_404(Usuario, pk=kwargs.get('pk'))
            if not (request.user.tiene_capacidad('gestionar_usuarios') and request.user.puede_gestionar_a(objeto)):
                return render(request, '403_forbidden.html', status=403)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # En el perfil propio no hay rol: nadie se cambia el rol a sí mismo
        if not self.es_perfil_propio:
            kwargs['roles_permitidos'] = self.request.user.roles_que_puede_gestionar()
        return kwargs

    def form_valid(self, form):
        # Validaciones adicionales antes de guardar
        dni = form.cleaned_data.get('dni')
        telefono_1 = form.cleaned_data.get('telefono_1')
        telefono_2 = form.cleaned_data.get('telefono_2')

        # Validar DNI único (excluyendo el usuario actual)
        if dni and Usuario.objects.filter(dni=dni).exclude(id=self.object.id).exists():
            messages.error(self.request, 'Ya existe un usuario con ese DNI.')
            return self.form_invalid(form)

        # Validar teléfonos si están presentes
        if telefono_1 and not re.fullmatch(r'\d{10}', telefono_1):
            messages.error(self.request, 'El teléfono debe tener exactamente 10 dígitos.')
            return self.form_invalid(form)

        if telefono_2 and not re.fullmatch(r'\d{10}', telefono_2):
            messages.error(self.request, 'El celular debe tener exactamente 10 dígitos.')
            return self.form_invalid(form)

        # El campo 'rol' es dinámico y no forma parte de Meta.fields, así que
        # ModelForm no lo aplica solo. Solo existe si se edita a otro, y sus
        # opciones (validadas por el form) son los roles que gestiona quien edita.
        if 'rol' in form.cleaned_data:
            form.instance.rol = form.cleaned_data['rol']

        # Si todo está bien, guardar y mostrar mensaje de éxito. form.instance
        # ya trae los valores nuevos: los anteriores se leen de la base.
        # Atómico: no puede quedar una edición sin su registro de auditoría.
        with transaction.atomic():
            anterior = Usuario.objects.get(pk=self.object.pk)
            response = super().form_valid(form)
            # El form guarda '' como None: eso no es un cambio, ni se muestra "None"
            def valor(usuario, campo):
                v = getattr(usuario, campo)
                return '' if v is None else v
            cambios = [(campo, valor(anterior, campo), valor(self.object, campo))
                       for campo in ('rol', 'email', 'dni', 'nombre_completo', 'is_active')]
            cambios = [(campo, antes, despues) for campo, antes, despues in cambios if antes != despues]
            if cambios:
                registrar_auditoria(
                    self.request, f'Editó la cuenta de {anterior.nombre_completo or anterior.dni}',
                    'Usuario', self.object.pk,
                    valor_anterior='; '.join(f'{campo}: {antes}' for campo, antes, _ in cambios),
                    valor_nuevo='; '.join(f'{campo}: {despues}' for campo, _, despues in cambios))
        messages.success(self.request, 'El usuario se ha editado correctamente.')
        return response
    
    def form_invalid(self, form):
        # Si hay errores en el formulario
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(self.request, f'{form.fields[field].label}: {error}')
        return super().form_invalid(form)
    


@capacidad_requerida('gestionar_mesas')
def editMesa(request, pk):
    mesa = get_object_or_404(MesaFinal, pk=pk)
    
    if request.method == 'POST':
        form = MesaFinalForm(request.POST, instance=mesa)
        
        if form.is_valid():
            # Obtener la fecha del formulario validado (ya procesada por Django)
            fecha_llamado = form.cleaned_data['llamado']
            
            # Obtener fecha actual
            fecha_actual = timezone.now()
            
            if fecha_llamado > fecha_actual:
                # Guardar el formulario directamente (Django ya manejó la conversión de fecha)
                form.save()
                messages.success(request, 'Mesa final actualizada correctamente.')
                return redirect('/mesas_lista/')
            else:
                messages.error(request, 'La fecha de llamado debe ser posterior a la fecha de hoy.')
                # Agregar error al formulario para mostrarlo en el template
                form.add_error('llamado', 'La fecha de llamado debe ser posterior a la fecha de hoy.')
                return render(request, 'registration/edit_mesa.html', {'form': form})
        else:
            # Si el formulario no es válido, mostrar errores
            messages.error(request, 'Datos del formulario inválidos.')
            return render(request, 'registration/edit_mesa.html', {'form': form})
    else:
        form = MesaFinalForm(instance=mesa)
    
    return render(request, 'registration/edit_mesa.html', {'form': form})

class editInscr(CapacidadRequeridaMixin, UpdateView):
    """Pasar una inscripción a final a otra mesa de la misma materia (#278).

    Mismas reglas que el resto de la gestión de mesas: la usa quien gestiona
    mesas, sobre inscripciones de alta y sin resultado. El estudiante no se
    cambia: para eso se da de baja la inscripción y se inscribe al otro. Un
    resultado se corrige desde "Cargar nota", con el motivo. El cambio de mesa
    queda en la auditoría.
    """
    capacidades_requeridas = ('gestionar_mesas',)
    queryset = InscripcionFinal.objects.de_alta().select_related('usuario', 'llamado__materia')
    form_class = InscripcionFinalForm
    template_name = 'registration/edit_inscr.html'
    success_url = '/inscripcion_finales_lista/'
    MOTIVO_CON_RESULTADO = ('La inscripción ya tiene el resultado cargado y es parte del acta, así que no se puede '
                            'cambiar de mesa. Si el resultado está mal, corregilo desde "Cargar nota", con el motivo.')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.object.tiene_resultado():
            context['motivo_bloqueo'] = self.MOTIVO_CON_RESULTADO
        return context

    def post(self, request, *args, **kwargs):
        inscripcion = self.get_object()
        if inscripcion.tiene_resultado():
            return HttpResponseRedirect(request.path)  # la pantalla muestra el motivo
        self.mesa_anterior = inscripcion.llamado
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        mesa = self.object.llamado
        if mesa.pk != self.mesa_anterior.pk:
            registrar_auditoria(
                self.request, f'Pasó a {self.object.usuario} a otra mesa de {mesa.materia}',
                'InscripcionFinal', self.object.pk,
                valor_anterior=bajas.describir(self.mesa_anterior), valor_nuevo=bajas.describir(mesa),
            )
            messages.success(self.request, f'{self.object.usuario} pasó a {bajas.describir(mesa)}.')
        return respuesta
     
class profileviews(TemplateView):
    model = Usuario 
  

def _dar_de_baja_y_avisar(request, objeto):
    """Da de baja y deja el mensaje para la próxima pantalla. True si se pudo."""
    try:
        bajas.dar_de_baja(request, objeto)
    except bajas.BajaNoPermitida as error:
        messages.error(request, str(error))
        return False
    messages.success(request, f'Se dio de baja {bajas.describir(objeto)}. No se borró nada: '
                              'se puede reactivar desde "Dados de baja".')
    return True


class DarDeBajaMixin:
    """Las confirmaciones de "Eliminar" ahora dan de baja: no se borra nada (#270).

    La pantalla muestra lo que se conserva y, si no se puede dar de baja (por
    ejemplo, una mesa con resultados en el acta), el motivo.
    """

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['descripcion'] = bajas.describir(self.object)
        context['conserva'] = bajas.lo_que_conserva(self.object)
        context['motivo_bloqueo'] = bajas.motivo_para_no_dar_de_baja(self.object, self.request)
        return context

    def form_valid(self, form):
        # Si no se puede, vuelve a la confirmación, que muestra el motivo
        if (bajas.motivo_para_no_dar_de_baja(self.object, self.request) is None
                and _dar_de_baja_y_avisar(self.request, self.object)):
            return HttpResponseRedirect(self.get_success_url())
        return HttpResponseRedirect(self.request.path)


class deleteUser(CapacidadRequeridaMixin, DarDeBajaMixin, DeleteView):
    capacidades_requeridas = ('gestionar_usuarios',)
    queryset = Usuario.objects.filter(is_active=True)
    template_name ='registration/delete_user.html'
    success_url = '/user_list'
    
class deleteInscripcion(CapacidadRequeridaMixin, DarDeBajaMixin, DeleteView):
    capacidades_requeridas = ('gestionar_mesas',)
    queryset = InscripcionFinal.objects.de_alta()
    template_name ='registration/delete_inscripcion.html'
    success_url = '/inscripcion_finales_lista'

class deleteMesa(CapacidadRequeridaMixin, DarDeBajaMixin, DeleteView):
    capacidades_requeridas = ('gestionar_mesas',)
    queryset = MesaFinal.objects.de_alta()
    template_name ='registration/delete_mesa.html'
    success_url = '/mesas_lista'


# Lo que se puede reactivar desde "Dados de baja" (#270): tipo de la URL ->
# (capacidad que hace falta, lo dado de baja de ese tipo).
DADOS_DE_BAJA = {
    'materia': ('gestionar_materias', lambda: Materia.objects.de_baja().select_related('carrera')
                .order_by('nombre_materia')),
    'mesa': ('gestionar_mesas', lambda: MesaFinal.objects.de_baja().select_related('materia')
             .order_by('-llamado')),
    'inscripcion': ('gestionar_mesas', lambda: InscripcionFinal.objects.de_baja()
                    .select_related('usuario', 'llamado__materia').order_by('-llamado__llamado')),
    'usuario': ('gestionar_usuarios', lambda: Usuario.objects.filter(is_active=False)
                .order_by('nombre_completo')),
}
MAXIMO_POR_SECCION = 200


def lista_dados_de_baja(request):
    """Lo dado de baja, con el botón para reactivarlo. Cada sección se ve solo
    con la capacidad que hace falta para gestionar eso (#270)."""
    secciones = {}
    for tipo, (capacidad, dados_de_baja) in DADOS_DE_BAJA.items():
        if request.user.tiene_capacidad(capacidad):
            qs = dados_de_baja()
            filas = list(qs[:MAXIMO_POR_SECCION])
            if tipo == 'usuario':
                # El botón Reactivar solo para las cuentas que se pueden gestionar
                for usuario in filas:
                    usuario.gestionable = request.user.puede_gestionar_a(usuario)
            secciones[tipo] = {'filas': filas, 'total': qs.count()}
    if not secciones:
        return render(request, '403_forbidden.html', status=403)
    return render(request, 'registration/dados_de_baja.html', {
        'secciones': secciones, 'maximo': MAXIMO_POR_SECCION,
    })


@require_http_methods(['POST'])
def reactivar(request, tipo, pk):
    if tipo not in DADOS_DE_BAJA:
        raise Http404
    capacidad, dados_de_baja = DADOS_DE_BAJA[tipo]
    if not request.user.tiene_capacidad(capacidad):
        return render(request, '403_forbidden.html', status=403)
    objeto = get_object_or_404(dados_de_baja(), pk=pk)
    try:
        bajas.reactivar(request, objeto)
    except bajas.BajaNoPermitida as error:
        messages.error(request, f'No se reactivó {bajas.describir(objeto)}: {error}')
    else:
        messages.success(request, f'Se reactivó {bajas.describir(objeto)}.')
    return redirect(f"{reverse('lista_dados_de_baja')}#{tipo}")
         

class institutoView(CreateView):
    model = Instituto
    form_class = institutoForms

    def form_valid(self, form):
        form.save()
        Instituto = form.cleaned_data.get('nombre_instituto')
        email = form.cleaned_data.get('email_instituto')
      
        
        return redirect('/')
    

class carreraView(CapacidadRequeridaMixin, CreateView):
    capacidades_requeridas = ('gestionar_materias',)
    model = Carrera
    form_class = carreraForm

    def form_valid(self, form):
        form.save()
        Carrera = form.cleaned_data.get('nombre_carrera')
        Resolucion = form.cleaned_data.get('num_resolucion')


        return redirect('/')

@capacidad_requerida('gestionar_materias')
def lista_carreras(request):
    carreras = Carrera.objects.all().order_by('nombre_carrera')
    return render(request, 'carreras/lista_carreras.html', {'carreras': carreras})

@capacidad_requerida('gestionar_materias')
def editar_carrera(request, id):
    carrera = get_object_or_404(Carrera, id=id)
    if request.method == 'POST':
        form = carreraForm(request.POST, instance=carrera)
        if form.is_valid():
            form.save()
            return redirect('lista_carreras')
    else:
        form = carreraForm(instance=carrera)
    return render(request, 'carreras/editar_carrera.html', {'form': form, 'carrera': carrera})

class listUser(CapacidadRequeridaMixin, TemplateView):
    """Solo sirve el HTML; las filas las pide el navegador a api_lista_usuarios."""
    capacidades_requeridas = ('gestionar_usuarios',)
    template_name = 'registration/list_user.html'


def api_lista_usuarios(request):
    if not request.user.puede_gestionar_usuarios():
        return JsonResponse({'error': 'No autorizado'}, status=403)

    # Los dados de baja (#270) están en la pantalla "Dados de baja".
    qs = Usuario.objects.filter(is_active=True).order_by('rol', 'nombre_completo')

    busqueda = _sin_acentos(request.GET.get('q', ''))
    if busqueda:
        # nombre_completo ignora tildes, igual que el resto de los buscadores
        # del sistema; dni/email se buscan tal cual (ya son case-insensitive
        # por icontains). La tabla de usuarios es chica, por eso resolver el
        # nombre acá en Python no es un problema (mismo criterio que
        # api_lista_mesas con las materias).
        ids_por_nombre = [
            uid for uid, nombre in qs.values_list('id', 'nombre_completo')
            if busqueda in _sin_acentos(nombre)
        ]
        qs = qs.filter(
            Q(id__in=ids_por_nombre) | Q(dni__icontains=busqueda) | Q(email__icontains=busqueda)
        )

    return _pagina_json(qs, request, lambda u: {
        'id': u.id,
        'email': u.email,
        'nombre_completo': u.nombre_completo,
        'dni': u.dni,
        'rol': u.rol,
        'rol_display': u.get_rol_display(),
        'gestionable': request.user.puede_gestionar_a(u),
    })


ROLES_AUDITABLES = ('Directivo', 'Secretario', 'Preceptor', 'Profesor')


class listAuditoria(CapacidadRequeridaMixin, ListView):
    capacidades_requeridas = ('ver_auditoria',)
    model = RegistroAuditoria
    template_name = 'registration/list_auditoria.html'
    paginate_by = 25

    def get_queryset(self):
        # Se filtra por el autor guardado en el registro, no por el usuario: si
        # la cuenta se borró, sus acciones siguen apareciendo (#271).
        queryset = RegistroAuditoria.objects.filter(autor_rol__in=ROLES_AUDITABLES)

        rol_filter = self.request.GET.get('rol')
        if rol_filter in ROLES_AUDITABLES:
            queryset = queryset.filter(autor_rol=rol_filter)

        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(autor_nombre__icontains=search) |
                Q(autor_dni__icontains=search) |
                Q(accion__icontains=search) |
                Q(motivo__icontains=search)
            )

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['roles'] = [(r, dict(Usuario.ROL_CHOICES)[r]) for r in ROLES_AUDITABLES]
        context['rol_actual'] = self.request.GET.get('rol', '')
        context['search_actual'] = self.request.GET.get('search', '')
        return context


def _sin_acentos(texto):
    """'Matemática' -> 'matematica'. Para que buscar sin tildes igual encuentre."""
    sin_tildes = unicodedata.normalize('NFD', str(texto or ''))
    sin_tildes = ''.join(c for c in sin_tildes if unicodedata.category(c) != 'Mn')
    return sin_tildes.lower().strip()


def _pagina_json(queryset, request, armar_fila, por_pagina=10):
    """Pagina en la base (LIMIT/OFFSET) y devuelve el JSON que consumen los listados."""
    paginator = Paginator(queryset, por_pagina)
    page = paginator.get_page(request.GET.get('page', 1))
    return JsonResponse({
        'results': [armar_fila(obj) for obj in page.object_list],
        'page': page.number,
        'num_pages': paginator.num_pages,
        'count': paginator.count,
    })


class listInscripcion(CapacidadRequeridaMixin, TemplateView):
    """Solo sirve el HTML; las filas las pide el navegador a api_lista_inscripciones."""
    # Mismo criterio que la API: puede_administrar() (#311)
    capacidades_requeridas = ('gestionar_mesas',)
    template_name = 'registration/list_inscripcion.html'


def api_lista_inscripciones(request):
    if not request.user.puede_administrar():
        return JsonResponse({'error': 'No autorizado'}, status=403)

    qs = InscripcionFinal.objects.de_alta().select_related('usuario', 'llamado__materia').order_by('usuario__nombre_completo')

    return _pagina_json(qs, request, lambda insc: {
        'id': insc.id,
        'usuario': str(insc.usuario),
        'llamado': str(insc.llamado),
    })


class listMesa(CapacidadRequeridaMixin, TemplateView):
    """Solo sirve el HTML; las filas las pide el navegador a api_lista_mesas."""
    # Mismo criterio que la API: gestiona mesas o es Profesor (#311)
    capacidades_requeridas = ('gestionar_mesas', 'cargar_notas')
    template_name = 'registration/mesas_finales_lista.html'


def api_lista_mesas(request):
    es_profesor = request.user.es_profesor() and not request.user.puede_gestionar_mesas()
    if not (request.user.puede_gestionar_mesas() or es_profesor):
        return JsonResponse({'error': 'No autorizado'}, status=403)

    qs = MesaFinal.objects.de_alta().select_related('materia').order_by('-llamado')
    if es_profesor:
        # El profesor solo ve las mesas de las materias que dicta
        qs = qs.filter(materia__profesor=request.user)

    busqueda = _sin_acentos(request.GET.get('q', ''))
    if busqueda:
        # La búsqueda del listado ignora tildes. Como 'translate' no existe en
        # SQLite, resolvemos las materias que coinciden acá (la tabla es chica)
        # y filtramos por id, que funciona igual en Postgres y en SQLite.
        ids = [
            mid for mid, nombre in Materia.objects.values_list('id', 'nombre_materia')
            if busqueda in _sin_acentos(nombre)
        ]
        qs = qs.filter(materia_id__in=ids)

    return _pagina_json(qs, request, lambda mesa: {
        'id': mesa.id,
        'materia': str(mesa.materia),
        'fecha': mesa.llamado.strftime('%d/%m/%Y'),
        'hora': mesa.llamado.strftime('%H:%M'),
        'aula': mesa.aula,
        'sede': mesa.sede,
        # inscripcion_vigente distingue "abierta de verdad" de "quedó abierta pero venció"
        'vigente': mesa.inscripcion_vigente(),
        'abierta': mesa.inscripcionAbierta,
    })
   
   
class showUser(ListView):
    model = Usuario
    template_name = 'registration/show_user.html'


def lista_materias_user(request):
    materias_con_requisitos = correlativas.materias_con_requisitos(request.user)
    for item in materias_con_requisitos:
        # La regla de las prácticas la decide el servidor (#288)
        item['practica'] = correlativas.es_practica(item['materia'])
    return render(request, 'materias/lista_materias_disponibles_user.html', {
        'materias_con_requisitos': materias_con_requisitos,
    })

def lista_materias_inscriptas_user(request):
    usuario = request.user.id
    materias_inscriptas = usuarios_materia.objects.filter(
        usuario_id=usuario,
        aprobada=False
    ).select_related('materia')
    
    return render(request, 'materias/lista_materias_inscriptas_user.html', {'materias': materias_inscriptas})

@capacidad_requerida('ver_reportes', 'cargar_notas')
def lista_materias_inscriptas_adm(request):
    if not (request.user.puede_administrar() or request.user.puede_cargar_notas()):
        return render(request, '403_forbidden.html', status=403)
    materias_inscriptas = usuarios_materia.objects.select_related('materia', 'usuario').order_by('usuario__nombre_completo')
    if request.user.es_profesor() and not request.user.is_superuser:
        # El profesor solo ve a sus propios alumnos, no los de toda la escuela
        materias_inscriptas = materias_inscriptas.filter(materia__profesor=request.user)
    return render(request, 'materias/lista_materias_inscriptas_adm.html', {'materias': materias_inscriptas})

@capacidad_requerida('ver_materias')
def lista_materias_admin(request):
    carreras = Carrera.objects.all()
    materias_all = Materia.objects.de_alta().order_by('anio')
    query_carrera = request.GET.get('carrera')
    query_anio = request.GET.get('anio')
    filters = Q()
    
    if query_carrera:
        filters &= Q(carrera__id=query_carrera)

    if query_anio:
        filters &= Q(anio=query_anio)

    if filters:
        materias_all = materias_all.filter(filters)

    paginator = Paginator(materias_all, 10)
    page = request.GET.get('page')
    try:
        materias = paginator.page(page)
    except PageNotAnInteger:
        materias = paginator.page(1)
    except EmptyPage:
        materias = paginator.page(paginator.num_pages)
    
    return render(request, 'materias/lista_materias_admin.html', {'materias': materias, 'carreras': carreras})    

def _guardar_materia(form):
    """Guarda; si otra persona cargó la misma materia recién (la base la rechaza), avisa como clean()."""
    try:
        with transaction.atomic():
            form.save()
    except IntegrityError:
        form.add_error('nombre_materia', 'Ya existe una materia con ese nombre en esa carrera y año.')
        return False
    return True


@capacidad_requerida('gestionar_materias')
def alta_materia(request):
    if request.method == 'POST':
        form = MateriaForm(request.POST)
        if form.is_valid() and _guardar_materia(form):
            return redirect('exito_alta_materia')
          
    else:
        form = MateriaForm()
    return render(request, 'materias/alta_materia.html', {'form': form})


def exito_cambios_materia(request):
    return render(request, 'materias/exito_cambios_materia.html')

def exito_alta_materia(request):
    return render(request, 'materias/exito_alta_materia.html')

@capacidad_requerida('gestionar_mesas')
def altaMesa(request):
    if request.method == 'POST':
        form = MesaFinalForm(request.POST)
        if form.is_valid():
            if form.cleaned_data['llamado'] > timezone.now():
                form.save()
                return redirect('list_mesa')
            form.add_error('llamado', 'La fecha de llamado debe ser posterior a la fecha de hoy.')

        # Cualquier error (fecha, materia+llamado duplicados, etc.) se muestra
        # arriba de la página al volver a renderizar el form con lo ya tipeado.
        for campo in form:
            for error in campo.errors:
                messages.error(request, f'{campo.label}: {error}')
        for error in form.non_field_errors():
            messages.error(request, error)
    else:
        form = MesaFinalForm()

    context = {
        'form': form,
        'carreras': Carrera.objects.all().order_by('nombre_carrera'),
        'anios': Materia.ANIO_CHOICES,
    }
    return render(request, 'finales/alta_mesa_final.html', context)

def lista_finales_user(request):
    finales_con_requisitos = correlativas.finales_con_requisitos(request.user)
    return render(request, 'finales/lista_finales_disponibles_user.html', {'finales_con_requisitos': finales_con_requisitos})

def lista_finales_inscriptos_user(request):
    usuario = request.user.id
    # #309: un Ausente viejo con aprobada NULL ya tiene resultado, no es inscripción vigente.
    finales_inscriptos = InscripcionFinal.objects.de_alta().sin_resultado().filter(
        usuario_id=usuario,
    )
    return render(request, 'finales/lista_finales_inscriptos_user.html', {'finales': finales_inscriptos})

def _finales_inscriptos_visibles(usuario):
    """
    Inscripciones a final que este usuario tiene permitido ver. Issue #175:
    antes filtraba aprobada=False | aprobada__isnull=True ("solo pendientes"),
    así que apenas se cargaba una nota aprobatoria la fila desaparecía del
    listado sin dejar forma de volver a encontrarla. Ahora trae todas; el
    estado (pendiente/aprobada/desaprobada/ausente) se ve con el badge.
    """
    qs = InscripcionFinal.objects.de_alta().select_related('llamado__materia', 'usuario')
    if usuario.es_profesor() and not usuario.is_superuser:
        # El profesor solo ve a sus propios alumnos, no los de toda la escuela
        qs = qs.filter(llamado__materia__profesor=usuario)
    return qs


def lista_finales_inscriptos_adm(request):
    """Solo sirve el HTML; las filas las pide el navegador a api_finales_inscriptos_adm."""
    if not (request.user.puede_administrar() or request.user.puede_cargar_notas()):
        return render(request, '403_forbidden.html', status=403)
    return render(request, 'finales/lista_finales_inscriptos_adm.html')


def api_finales_inscriptos_adm(request):
    if not (request.user.puede_administrar() or request.user.puede_cargar_notas()):
        return JsonResponse({'error': 'No autorizado'}, status=403)

    qs = _finales_inscriptos_visibles(request.user).order_by('usuario__nombre_completo')

    busqueda = request.GET.get('q', '').strip()
    if busqueda:
        qs = qs.filter(
            Q(llamado__materia__nombre_materia__icontains=busqueda) |
            Q(usuario__nombre_completo__icontains=busqueda)
        )

    paginator = Paginator(qs, 10)
    page = paginator.get_page(request.GET.get('page', 1))
    finales = list(page.object_list)

    # Una sola query para las notas de toda la página, en vez de una por fila
    pares = {(f.usuario_id, f.llamado.materia_id) for f in finales}
    notas_por_par = defaultdict(list)
    if pares:
        for nota in usuarios_materia.objects.filter(
            usuario_id__in={p[0] for p in pares},
            materia_id__in={p[1] for p in pares},
        ):
            notas_por_par[(nota.usuario_id, nota.materia_id)].append(nota.nota_final)

    ahora = timezone.now()

    def notas_de(f):
        # InscripcionFinal.nota es el resultado de ESTE llamado en particular.
        if f.nota is not None:
            return [f.nota]
        # Compatibilidad con resultados cargados antes de que existiera ese
        # campo: solo quedaron en usuarios_materia, que guarda UNA nota por
        # materia (no por mesa). Si la mesa de esta fila todavía no pasó, es
        # imposible que ya tenga nota de este llamado, así que no se muestra
        # (evita el falso "ya tiene nota X" con la nota de otro intento).
        if f.llamado.llamado > ahora:
            return []
        return notas_por_par.get((f.usuario_id, f.llamado.materia_id), [])

    return JsonResponse({
        'results': [{
            'id': f.id,
            'mesa_id': f.llamado_id,
            'materia': str(f.llamado.materia),
            'anio': f.llamado.materia.anio,
            'fecha': f.llamado.llamado.strftime('%d/%m/%Y'),
            'hora': f.llamado.llamado.strftime('%H:%M'),
            'estudiante': f.usuario.nombre_completo,
            'dni': f.usuario.dni,
            'notas': notas_de(f),
            'ausente': f.ausente,
        } for f in finales],
        'page': page.number,
        'num_pages': paginator.num_pages,
        'count': paginator.count,
    })

@capacidad_requerida('abrir_inscripciones')
def inscripcionMesa(request):
    if request.method == 'POST':
        form = InscripcionFinalForm(request.POST)
        if form.is_valid():
            form.save()
            # Antes: redirect('finales/inscripcion_final.html'), una ruta de
            # template (no un nombre de URL) - Django la toma como URL
            # literal y nunca resuelve a nada real (404 tras un alta exitosa).
            return redirect('exito_inscripcion_final')
    else:
        form = InscripcionFinalForm()
    return render(request, 'finales/inscripcion_final.html', {'form': form})

def exito_inscripcion_final(request):
    return render(request, 'finales/exito_inscripcion_final.html')

################################################################
@capacidad_requerida('gestionar_mesas')
def inscripcionFinal(request):
    """Inscripción manual de un estudiante a una mesa de final (Preceptor/Directivo/Secretario)."""
    anios_por_estudiante = defaultdict(set)
    for anio, usuario_id in usuarios_materia.objects.values_list('materia__anio', 'usuario_id'):
        anios_por_estudiante[usuario_id].add(str(anio))

    estudiantes = list(
        Usuario.obtener_estudiantes().prefetch_related('carrera')
    )
    for estudiante in estudiantes:
        estudiante.anios_csv = ','.join(sorted(anios_por_estudiante.get(estudiante.id, [])))
        estudiante.carreras_csv = ','.join(str(c.id) for c in estudiante.carrera.all())

    context = {
        'estudiantes': estudiantes,
        'carreras': Carrera.objects.all().order_by('nombre_carrera'),
        'anios': Materia.ANIO_CHOICES,
    }
    return render(request, 'finales/inscripcion_final_adm.html', context)


def _motivo_rechazo_final(usuario, mesa):
    """El mismo motivo que muestra la lista de finales para esta mesa, si lo hay."""
    for item in correlativas.finales_con_requisitos(usuario):
        if item['mesa'].id == mesa.id and not item['disponible']:
            return item['motivo']
    return None


# Requiere POST (con CSRF): un GET que mutara acá se podía disparar con un
# simple link o <img> de un sitio externo sin que el alumno lo pidiera (SEC-09).
@require_http_methods(['POST'])
@capacidad_requerida('inscribirse')
def inscripcionFinalEst(request, final_id):
    final = get_object_or_404(MesaFinal.objects.de_alta(), id=final_id)
    inscripcion_usuario = request.user

    # Verificar si ya existe la inscripción
    if InscripcionFinal.objects.de_alta().filter(usuario=inscripcion_usuario, llamado=final).exists():
        messages.warning(request, 'Ya estás inscrito en este final.')
        return redirect('/inscripcionFinalEst/')

    # Verificar que la mesa esté dentro de su período de inscripción
    if not final.inscripcion_vigente():
        messages.error(request, 'La inscripción para esta mesa de final está cerrada.')
        return redirect('/inscripcionFinalEst/')

    # Validar la inscripción
    if validar_inscripcion_final(inscripcion_usuario.id, final.materia_id):
        InscripcionFinal.objects.create(usuario=inscripcion_usuario, llamado=final)
        messages.success(request, 'Te has inscrito exitosamente en el final.')
        return redirect('/inscripcionFinalEst/')

    motivo = _motivo_rechazo_final(inscripcion_usuario, final)
    if motivo:
        messages.error(request, f'No puedes inscribirte en este final: {motivo}.')
    else:
        messages.error(request, 'No cumples con los requisitos para inscribirte en este final.')
    return redirect('/inscripcionFinalEst/')

@capacidad_requerida('abrir_inscripciones')
def obtener_materias_estudiante(request):
    """Vista AJAX: materias con inscripción abierta que pertenecen a la carrera del estudiante"""
    estudiante_id = request.GET.get('estudiante_id')
    if not estudiante_id:
        return JsonResponse({'status': 'error', 'message': 'ID de estudiante requerido'})

    estudiante = get_object_or_404(Usuario, id=estudiante_id)
    materias = Materia.objects.de_alta().filter(
        inscripcionAbierta=True,
        carrera__in=estudiante.carrera.all()
    ).order_by('nombre_materia')

    return JsonResponse({
        'status': 'success',
        'materias': [{'id': m.id, 'nombre': m.nombre_materia} for m in materias]
    })

@capacidad_requerida('abrir_inscripciones')
def inscripcionMateria(request):
    if request.method == 'POST':
        inscripcion_usuario = request.POST['usuario']
        inscripcion_materia = request.POST['materia']
        form = InscripcionMateriaForm(request.POST)
        if form.is_valid():
            # Issue #174: este chequeo contaba CUALQUIER registro histórico
            # (count() < 1), así que un alumno en RECURSA o ABANDONO -que sí
            # puede volver a inscribirse- quedaba bloqueado como "ya
            # inscripto" sin tener ninguna inscripción activa. Mismo criterio
            # que ya usa inscripcionMateriaEst (autoinscripción del alumno).
            if not correlativas.tiene_inscripcion_activa(inscripcion_usuario, inscripcion_materia):
                form.save()
                return redirect('exito_inscripcion_mesa')  # Redirige a pagina de exito de alta de mesa
            else:
                return redirect('error_inscripcion_adm')
    else:
        form = InscripcionMateriaForm()
    return render(request, 'materias/inscripcion_materia_adm.html',  {'form': form})

@require_http_methods(['POST'])
@capacidad_requerida('inscribirse')
def inscripcionMateriaEst(request, materia_id, modalidad):
    """
    Inscribe al usuario logueado en una materia. Requiere POST (con CSRF): un
    GET que mutara acá se podía disparar con un simple link o <img> de un
    sitio externo sin que el alumno lo pidiera.
    """
    materia = get_object_or_404(Materia, id=materia_id)
    inscripcion_usuario = request.user

    # Si ya tiene una cursada activa de esta materia no puede reinscribirse;
    # si lo que tiene es RECURSA/ABANDONO, sí puede (recursar).
    if correlativas.tiene_inscripcion_activa(inscripcion_usuario.id, materia_id):
        messages.warning(request, 'Ya estás inscrito en esta materia.')
        return redirect('/inscripcionMateriaEst')

    # Las mismas reglas que ofrece la pantalla: materia de su carrera, de alta,
    # con la inscripción abierta y las correlativas cumplidas, y una modalidad
    # permitida (#288). Antes solo las aplicaba la pantalla.
    motivo = correlativas.motivo_para_no_inscribir(inscripcion_usuario, materia, modalidad)
    if motivo:
        messages.error(request, f'No podés inscribirte en {materia}: {motivo}.')
        return redirect('/inscripcionMateriaEst')

    usuarios_materia.objects.create(usuario=inscripcion_usuario, materia=materia, modalidad=modalidad)
    messages.success(request, 'Te has inscrito exitosamente en la materia.')
    return redirect('/inscripcionMateriaEst')

def exito_inscripcion_mesa(request):
    return render(request, 'finales/exito_inscripcion_mesa.html')

def error_inscripcion_adm(request):
    return render(request, 'finales/error_inscripcion_adm.html')

def error_inscripcion_est(request):#No tenes la nota de cursada minima
    return render(request, 'finales/error_inscripcion_est.html')
def error_inscripcion_est1(request):#No tenes la nota de cursada minima
    return render(request, 'finales/error_inscripcion_est1.html')
def error_inscripcion_est2(request):#Ya tenes nota de final no te podes volver a inscribir
    return render(request, 'finales/error_inscripcion_est2.html')
def error_inscripcion_est3(request):#No estas inscripto a la materia
    return render(request, 'finales/error_inscripcion_est3.html')
def error_inscripcion_est5(request):#No aprobaste la correlativa
    return render(request, 'finales/error_inscripcion_est5.html')
def error_inscripcion_est6(request):#No cursaste la correlativa
    return render(request, 'finales/error_inscripcion_est6.html')
    
def _describir_notas(notas):
    """'nota de cursada 7, nota final sin cargar', para el valor anterior/nuevo de la auditoría."""
    nombres = {'nota_cursada': 'nota de cursada', 'nota_final': 'nota final'}
    return ', '.join(
        f'{nombres.get(campo, campo)} {"sin cargar" if valor is None else valor}'
        for campo, valor in notas.items()
    )


def _cargar_nota_de_fila(usuario, fila, carrera_obj, numero_fila, errores, request=None):
    """
    Si la fila del CSV de carga masiva de usuarios trae columna 'Materia',
    busca (o crea) la inscripción de ese usuario a esa materia y le carga
    Modalidad / Nota de cursada / Nota de final si vienen. Así una misma
    carga sirve para dar de alta al usuario y para cargarle la nota, sin
    necesidad de un archivo aparte. Devuelve True si cargó algo.
    """
    nombre_materia = (fila.get('Materia') or '').strip()
    if not nombre_materia:
        return False

    materias_candidatas = Materia.objects.filter(nombre_materia__iexact=nombre_materia)
    if carrera_obj:
        materias_candidatas = materias_candidatas.filter(carrera=carrera_obj)
    # Si hay una de alta y otra dada de baja con el mismo nombre, va la de alta (#270)
    materia = materias_candidatas.order_by('-activo', 'pk').first()
    if not materia:
        errores.append(f'Fila {numero_fila}: Materia no encontrada ({nombre_materia})')
        return False

    inscripcion, _creada = usuarios_materia.objects.get_or_create(usuario=usuario, materia=materia)

    modalidad = (fila.get('Modalidad') or '').strip()
    if modalidad:
        modalidades_validas = {codigo for codigo, _etiqueta in MODALIDAD_CHOICES}
        if modalidad not in modalidades_validas:
            errores.append(
                f'Fila {numero_fila}: Modalidad inválida ({modalidad}). Opciones: {", ".join(modalidades_validas)}'
            )
        else:
            inscripcion.modalidad = modalidad

    cargo_algo = False
    cambios = []
    for columna, campo in (('Nota de cursada', 'nota_cursada'), ('Nota de final', 'nota_final')):
        valor = (fila.get(columna) or '').strip()
        if not valor:
            continue
        try:
            nota = float(valor.replace(',', '.'))
            if not (0 <= nota <= 10):
                raise ValueError
        except ValueError:
            errores.append(f'Fila {numero_fila}: {columna} inválida ({valor})')
            continue
        anterior = getattr(inscripcion, campo)
        setattr(inscripcion, campo, nota)
        if campo == 'nota_final':
            inscripcion.aprobada = nota >= 4
        cargo_algo = True
        if request is not None and anterior != nota:
            # Antes la carga masiva cambiaba notas sin dejar rastro (#271).
            cambios.append((campo, anterior, nota))

    inscripcion.save()
    for campo, anterior, nota in cambios:
        registrar_auditoria(
            request, f'Cargó por CSV la {_describir_notas({campo: nota})} a {usuario.nombre_completo} en {materia}',
            'usuarios_materia', inscripcion.pk,
            valor_anterior=_describir_notas({campo: anterior}), valor_nuevo=_describir_notas({campo: nota}),
        )
    return cargo_algo


@capacidad_requerida('gestionar_usuarios')
def cargar_usuarios(request):
    roles_permitidos = request.user.roles_que_puede_gestionar()
    if request.method == 'POST':
        formulario = ArchivoForm(request.POST, request.FILES, roles_permitidos=roles_permitidos)
        
        if 'csv_file' not in request.FILES:
            messages.error(request, 'Por favor seleccione un archivo CSV.')
            formulario = ArchivoForm(roles_permitidos=roles_permitidos)
            return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})
        
        if formulario.is_valid():
            archivo_csv = request.FILES['csv_file']
            
            try:
                # Intentar diferentes encodings
                contenido = None
                for encoding in ['utf-8', 'latin1', 'iso-8859-1', 'cp1252']:
                    try:
                        archivo_csv.seek(0)
                        contenido = archivo_csv.read().decode(encoding)
                        break
                    except UnicodeDecodeError:
                        continue
                
                if contenido is None:
                    messages.error(request, 'No se pudo leer el archivo. Verifique la codificación.')
                    return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})
                
                # Procesar CSV. Acepta comas o punto y coma (Excel en castellano),
                # y los encabezados de la planilla de la institución (#285).
                lineas = contenido.lstrip('\ufeff').splitlines()
                delimitador = carga_masiva.detectar_delimitador(lineas[0] if lineas else '')
                reader = csv.DictReader(lineas, delimiter=delimitador)
                reader.fieldnames = carga_masiva.normalizar_encabezados(reader.fieldnames)
                # Rol de las filas que no traen la columna Rol: lo elige quien sube el archivo
                rol_por_defecto = formulario.cleaned_data.get('rol_por_defecto') or Usuario.ESTUDIANTE

                usuarios_creados = 0
                usuarios_duplicados = 0
                notas_cargadas = 0
                errores = []
                # DNI -> contraseña generada, para mostrarla una sola vez en
                # la pantalla de resultado (no queda guardada en ningún lado).
                credenciales_generadas = []
                resumen_docentes = carga_masiva.ResumenDocentes()
                # DNIs ya vistos en este archivo: un docente ocupa una fila por
                # materia, y no cuenta como "ya existía" en cada una.
                dnis_vistos = set()
                docente_anterior = None

                # Validar encabezados requeridos. El email quedó opcional (el
                # login es por DNI), por eso no está en esta lista.
                campos_requeridos = ['Nombre estudiante', 'Documento estudiante']
                if not all(campo in reader.fieldnames for campo in campos_requeridos):
                    messages.error(request, 'El archivo debe tener una columna con el nombre (Nombre, Nombre y '
                                            'Apellido o Nombre estudiante) y otra con el DNI (DNI, Documento o '
                                            'Documento estudiante).')
                    return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})

                for numero_fila, fila in enumerate(reader, start=2):
                    try:
                        # Campos obligatorios
                        email = (fila.get('Correo electrónico') or '').strip()
                        nombre_completo = (fila.get('Nombre estudiante') or '').strip()
                        apellido = (fila.get('Apellido') or '').strip()
                        if nombre_completo and apellido:
                            nombre_completo = f'{nombre_completo} {apellido}'
                        dni_str = re.sub(r'[\s.]', '', fila.get('Documento estudiante') or '')

                        # El rol va primero: de él depende qué es la columna Materia.
                        # Sin columna Rol, el que se eligió al subir el archivo.
                        texto_rol = (fila.get('Rol') or '').strip()
                        rol = carga_masiva.rol_canonico(texto_rol or rol_por_defecto)
                        if rol is None:
                            roles_validos = [valor for valor, _ in Usuario.ROL_CHOICES if valor in roles_permitidos]
                            errores.append(f'Fila {numero_fila}: Rol inválido ({texto_rol}). '
                                           f'Opciones: {", ".join(roles_validos)}')
                            docente_anterior = None
                            continue
                        if rol not in roles_permitidos:
                            errores.append(f'Fila {numero_fila}: no podés dar de alta usuarios con rol {rol}.')
                            docente_anterior = None
                            continue

                        # Planilla de docentes de la institución: una fila por
                        # materia, con el nombre (y a veces el DNI y el mail)
                        # vacíos en las filas siguientes del mismo docente.
                        if rol == Usuario.PROFESOR and docente_anterior and (
                                (not nombre_completo and dni_str in ('', docente_anterior['dni']))
                                or (nombre_completo == docente_anterior['nombre'] and not dni_str)):
                            nombre_completo = docente_anterior['nombre']
                            dni_str = docente_anterior['dni']
                            email = email or docente_anterior['email']
                        docente_anterior = None

                        # Validaciones básicas
                        if not nombre_completo or not dni_str:
                            errores.append(f'Fila {numero_fila}: Campos obligatorios faltantes (nombre o DNI)')
                            continue

                        # Validar email (opcional). '' -> None: el campo del
                        # modelo es null=True+unique para permitir varias
                        # cuentas sin email sin chocar entre sí.
                        if email:
                            from django.core.validators import validate_email
                            try:
                                validate_email(email)
                            except:
                                errores.append(f'Fila {numero_fila}: Email inválido ({email})')
                                continue
                        else:
                            email = None

                        # Validar y convertir DNI
                        try:
                            dni = int(dni_str)
                            if dni <= 0:
                                raise ValueError()
                        except ValueError:
                            errores.append(f'Fila {numero_fila}: DNI inválido ({dni_str})')
                            continue

                        # Si el usuario ya existe no se recrea, pero igual se le
                        # carga la materia/nota (y se le suma la carrera) si la
                        # fila las trae: así no hace falta un CSV aparte para
                        # cargar notas de alumnos que ya están en el sistema.
                        duplicado_query = Q(dni=dni)
                        if email:
                            duplicado_query |= Q(email=email)
                        usuario_existente = Usuario.objects.filter(duplicado_query).first()
                        if usuario_existente:
                            if not request.user.puede_gestionar_a(usuario_existente):
                                errores.append(f'Fila {numero_fila}: el DNI {dni} es de una cuenta que no '
                                               'podés gestionar. No se cambió nada.')
                                continue
                            if usuario_existente.dni not in dnis_vistos:
                                usuarios_duplicados += 1
                                dnis_vistos.add(usuario_existente.dni)
                            tiene_materia = bool((fila.get('Materia') or '').strip())
                            if rol == Usuario.PROFESOR or usuario_existente.es_profesor():
                                # Un docente nunca se inscribe como estudiante (#285)
                                if rol == Usuario.PROFESOR and usuario_existente.es_profesor():
                                    carga_masiva.asignar_materia(request, usuario_existente, fila, numero_fila,
                                                                 resumen_docentes)
                                    docente_anterior = {'nombre': nombre_completo, 'dni': dni_str, 'email': email or ''}
                                elif rol == Usuario.PROFESOR or tiene_materia:
                                    errores.append(
                                        f'Fila {numero_fila}: el DNI {dni} ya está cargado como '
                                        f'{usuario_existente.get_rol_display()} y la fila es de '
                                        f'{dict(Usuario.ROL_CHOICES)[rol]}. No se cambió nada.')
                                continue
                            if not usuario_existente.es_estudiante():
                                if tiene_materia:
                                    errores.append(
                                        f'Fila {numero_fila}: el DNI {dni} es de '
                                        f'{usuario_existente.get_rol_display()}: '
                                        'solo a estudiantes se les cargan materias y notas.')
                                continue
                            carrera_para_notas = None
                            if (fila.get('Carrera') or '').strip():
                                carrera_para_notas = carga_masiva.buscar_carrera(fila['Carrera'])
                                if carrera_para_notas and not usuario_existente.carrera.filter(id=carrera_para_notas.id).exists():
                                    usuario_existente.carrera.add(carrera_para_notas)
                            if _cargar_nota_de_fila(usuario_existente, fila, carrera_para_notas, numero_fila, errores,
                                                    request=request):
                                notas_cargadas += 1
                            continue

                        # Campos opcionales con validaciones
                        username = fila.get('Username', '').strip() or str(dni)
                        
                        # Fecha de nacimiento
                        fecha_nac = None
                        if fila.get('Fecha nacimiento', '').strip():
                            try:
                                from datetime import datetime
                                fecha_str = fila['Fecha nacimiento'].strip()
                                formatos = ['%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y']
                                for formato in formatos:
                                    try:
                                        fecha_nac = datetime.strptime(fecha_str, formato).date()
                                        break
                                    except ValueError:
                                        continue
                            except:
                                errores.append(f'Fila {numero_fila}: Fecha inválida ({fecha_str})')
                                continue
                        
                        # Teléfonos
                        telefono_1 = None
                        telefono_2 = None
                        
                        if fila.get('Telefono 1', '').strip():
                            telefono_1 = fila['Telefono 1'].strip()
                            if not re.fullmatch(r'\d{10}', telefono_1):
                                errores.append(f'Fila {numero_fila}: Teléfono 1 debe tener exactamente 10 dígitos')
                                continue

                        if fila.get('Telefono 2', '').strip():
                            telefono_2 = fila['Telefono 2'].strip()
                            if not re.fullmatch(r'\d{10}', telefono_2):
                                errores.append(f'Fila {numero_fila}: Teléfono 2 debe tener exactamente 10 dígitos')
                                continue
                        
                        # Estado civil (validar que sea una opción válida)
                        estado_civil = fila.get('Estado civil', '').strip()
                        estados_validos = ['Soltero', 'Soltera', 'Casado', 'Casada', 'Divorciado', 'Divorciada', 'Viudo', 'Viuda']
                        if estado_civil and estado_civil not in estados_validos:
                            errores.append(f'Fila {numero_fila}: Estado civil inválido. Opciones: {", ".join(estados_validos)}')
                            continue
                        
                        # Sexo
                        sexo = fila.get('Sexo', '').strip().upper()
                        if sexo and sexo not in ['M', 'F', 'MASCULINO', 'FEMENINO']:
                            errores.append(f'Fila {numero_fila}: Sexo inválido. Usar: M, F, Masculino o Femenino')
                            continue
                        
                        # Normalizar sexo
                        if sexo in ['MASCULINO']:
                            sexo = 'M'
                        elif sexo in ['FEMENINO']:
                            sexo = 'F'
                        
                        # Buscar carrera si se especifica. A un docente no se lo
                        # rechaza por eso: la carrera solo sirve para ubicar la
                        # materia que dicta, y el resumen avisa que no está (#285).
                        carrera_obj = None
                        if (fila.get('Carrera') or '').strip():
                            carrera_obj = carga_masiva.buscar_carrera(fila['Carrera'])
                            if carrera_obj is None and rol != Usuario.PROFESOR:
                                errores.append(f'Fila {numero_fila}: Carrera no encontrada ({fila["Carrera"].strip()})')
                                continue
                        
                        # Crear usuario según el rol. Contraseña aleatoria por
                        # usuario (antes del primer login, que la obliga a cambiar).
                        password = generar_password_aleatoria()

                        if rol == 'Estudiante':
                            matricula = fila.get('Matricula', str(dni))  # Usar DNI como matrícula por defecto
                            
                            usuario = Estudiante.objects.create_user(
                                email=email,
                                nombre_completo=nombre_completo,
                                dni=dni,
                                username=username,
                                password=password,
                                hasher=HASHER_PROVISORIO,
                                matricula=matricula,
                                fecha_nac=fecha_nac,
                                telefono_1=telefono_1,
                                telefono_2=telefono_2,
                                direccion=fila.get('Direccion', '').strip() or None,
                                localidad=fila.get('Localidad', '').strip() or None,
                                ciudad=fila.get('Ciudad', '').strip() or None,
                                nacionalidad=fila.get('Nacionalidad', 'Argentina').strip(),
                                estado_civil=estado_civil or None,
                                sexo=sexo or None,
                                rol=rol
                            )
                            
                        elif rol == 'Profesor':
                            especialidad = fila.get('Especialidad', '').strip() or 'No especificada'
                            
                            usuario = Profesor.objects.create_user(
                                email=email,
                                nombre_completo=nombre_completo,
                                dni=dni,
                                username=username,
                                password=password,
                                hasher=HASHER_PROVISORIO,
                                fecha_nac=fecha_nac,
                                telefono_1=telefono_1,
                                telefono_2=telefono_2,
                                direccion=fila.get('Direccion', '').strip() or None,
                                localidad=fila.get('Localidad', '').strip() or None,
                                ciudad=fila.get('Ciudad', '').strip() or None,
                                nacionalidad=fila.get('Nacionalidad', 'Argentina').strip(),
                                estado_civil=estado_civil or None,
                                sexo=sexo or None,
                                rol=rol,
                                especialidad=especialidad
                            )
                            
                        elif rol == 'Directivo':
                            cargo = fila.get('Cargo', '').strip() or 'No especificado'
                            
                            usuario = Directivo.objects.create_user(
                                email=email,
                                nombre_completo=nombre_completo,
                                dni=dni,
                                username=username,
                                password=password,
                                hasher=HASHER_PROVISORIO,
                                fecha_nac=fecha_nac,
                                telefono_1=telefono_1,
                                telefono_2=telefono_2,
                                direccion=fila.get('Direccion', '').strip() or None,
                                localidad=fila.get('Localidad', '').strip() or None,
                                ciudad=fila.get('Ciudad', '').strip() or None,
                                nacionalidad=fila.get('Nacionalidad', 'Argentina').strip(),
                                estado_civil=estado_civil or None,
                                sexo=sexo or None,
                                rol=rol,
                                cargo=cargo
                            )
                            
                        elif rol == 'Preceptor':
                            area = fila.get('Area', '').strip() or 'No especificada'
                            
                            usuario = Preceptor.objects.create_user(
                                email=email,
                                nombre_completo=nombre_completo,
                                dni=dni,
                                username=username,
                                password=password,
                                hasher=HASHER_PROVISORIO,
                                fecha_nac=fecha_nac,
                                telefono_1=telefono_1,
                                telefono_2=telefono_2,
                                direccion=fila.get('Direccion', '').strip() or None,
                                localidad=fila.get('Localidad', '').strip() or None,
                                ciudad=fila.get('Ciudad', '').strip() or None,
                                nacionalidad=fila.get('Nacionalidad', 'Argentina').strip(),
                                estado_civil=estado_civil or None,
                                sexo=sexo or None,
                                rol=rol,
                                area=area
                            )
                            
                        else:  # Usuario base para Administrador, Bibliotecario, etc.
                            usuario = Usuario.objects.create_user(
                                email=email,
                                nombre_completo=nombre_completo,
                                dni=dni,
                                username=username,
                                password=password,
                                hasher=HASHER_PROVISORIO,
                                fecha_nac=fecha_nac,
                                telefono_1=telefono_1,
                                telefono_2=telefono_2,
                                direccion=fila.get('Direccion', '').strip() or None,
                                localidad=fila.get('Localidad', '').strip() or None,
                                ciudad=fila.get('Ciudad', '').strip() or None,
                                nacionalidad=fila.get('Nacionalidad', 'Argentina').strip(),
                                estado_civil=estado_civil or None,
                                sexo=sexo or None,
                                rol=rol
                            )
                        
                        # Asignar carrera si se encontró
                        if carrera_obj:
                            usuario.carrera.add(carrera_obj)

                        # Materia: para un estudiante, la inscripción con sus notas;
                        # para un docente, la materia que dicta (#285).
                        if rol == Usuario.PROFESOR:
                            carga_masiva.asignar_materia(request, usuario, fila, numero_fila, resumen_docentes)
                            docente_anterior = {'nombre': nombre_completo, 'dni': dni_str, 'email': email or ''}
                        elif rol == Usuario.ESTUDIANTE:
                            if _cargar_nota_de_fila(usuario, fila, carrera_obj, numero_fila, errores, request=request):
                                notas_cargadas += 1
                        elif (fila.get('Materia') or '').strip():
                            errores.append(f'Fila {numero_fila}: se creó a {nombre_completo}, pero se ignoró la '
                                           'Materia: solo a estudiantes se les cargan materias y notas.')

                        credenciales_generadas.append({'dni': dni, 'email': email, 'password': password})
                        usuarios_creados += 1
                        dnis_vistos.add(str(dni))
                        
                    except IntegrityError as e:
                        if 'UNIQUE constraint' in str(e):
                            usuarios_duplicados += 1
                        else:
                            errores.append(f'Fila {numero_fila}: Error de integridad - {str(e)}')
                    except Exception as e:
                        errores.append(f'Fila {numero_fila}: Error inesperado - {str(e)}')
                
                materias_asignadas = resumen_docentes.asignadas
                if usuarios_creados or notas_cargadas or materias_asignadas:
                    registrar_auditoria(
                        request,
                        f'Carga masiva de usuarios ({archivo_csv.name}): {usuarios_creados} creado(s), '
                        f'{usuarios_duplicados} ya existían, {notas_cargadas} fila(s) con notas, '
                        f'{materias_asignadas} materia(s) asignada(s) a docentes, {len(errores)} error(es)',
                        'Usuario',
                    )

                # Mostrar resultados
                resultado = {
                    'usuarios_creados': usuarios_creados,
                    'usuarios_duplicados': usuarios_duplicados,
                    'notas_cargadas': notas_cargadas,
                    'materias_asignadas': materias_asignadas,
                    'resumen_docentes': resumen_docentes,
                    'credenciales_generadas': credenciales_generadas,
                }
                if errores or resumen_docentes.hay_avisos:
                    partes = [f'{usuarios_creados} usuario(s) creado(s)']
                    if notas_cargadas:
                        partes.append(f'{notas_cargadas} nota(s) cargada(s)')
                    if materias_asignadas:
                        partes.append(f'{materias_asignadas} materia(s) asignada(s) a docentes')
                    messages.warning(request, ', '.join(partes) + ', con algunas advertencias.')
                    return render(request, 'registration/warning_carga_masiva.html', {
                        **resultado,
                        'errores': errores[:20],  # Mostrar máximo 20 errores
                    })
                elif usuarios_creados > 0 or notas_cargadas > 0 or materias_asignadas or resumen_docentes.hay_docentes:
                    partes = []
                    if usuarios_creados:
                        partes.append(f'{usuarios_creados} usuario(s) creado(s)')
                    if notas_cargadas:
                        partes.append(f'{notas_cargadas} nota(s) cargada(s)')
                    if materias_asignadas:
                        partes.append(f'{materias_asignadas} materia(s) asignada(s) a docentes')
                    if not partes:
                        partes.append('Los docentes ya tenían cargadas esas materias')
                    messages.success(request, ', '.join(partes) + ' correctamente.')
                    return render(request, 'registration/exito_carga_masiva.html', resultado)
                elif usuarios_duplicados > 0:
                    messages.warning(request, f'{usuarios_duplicados} usuario(s) ya existían en el sistema; no había notas para cargarles.')
                    return render(request, 'registration/warning_carga_masiva.html', {
                        'usuarios_creados': 0,
                        'usuarios_duplicados': usuarios_duplicados,
                        'notas_cargadas': 0,
                        'errores': []
                    })
                else:
                    messages.error(request, 'No se pudo procesar ninguna fila del archivo.')
                    return render(request, 'registration/cargar_usuarios.html', {
                        'formulario': formulario,
                        'errores': errores[:20]
                    })
                    
            except Exception as e:
                messages.error(request, f'Error procesando archivo: {str(e)}')
                return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})
        else:
            # Formulario no válido
            return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})
    
    else:
        formulario = ArchivoForm(roles_permitidos=roles_permitidos)
    
    return render(request, 'registration/cargar_usuarios.html', {'formulario': formulario})

@capacidad_requerida('gestionar_materias')
def alta_masiva_materia(request):
    if request.method == 'POST':
        form = ArchivoForm(request.POST, request.FILES)

        if 'csv_file' not in request.FILES:
            messages.error(request, 'Por favor seleccione un archivo CSV.')
            return render(request, 'materias/alta_masiva_materia.html', {'form': ArchivoForm()})

        if not form.is_valid():
            return render(request, 'materias/alta_masiva_materia.html', {'form': form})

        archivo_csv = request.FILES['csv_file']

        try:
            contenido = None
            for encoding in ['utf-8', 'latin1', 'iso-8859-1', 'cp1252']:
                try:
                    archivo_csv.seek(0)
                    contenido = archivo_csv.read().decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue

            if contenido is None:
                messages.error(request, 'No se pudo leer el archivo. Verifique la codificación.')
                return render(request, 'materias/alta_masiva_materia.html', {'form': form})

            reader = csv.DictReader(contenido.splitlines(), delimiter=',')

            campos_requeridos = ['Nombre materia', 'Carrera']
            if not reader.fieldnames or not all(campo in reader.fieldnames for campo in campos_requeridos):
                messages.error(request, f'El archivo debe contener las columnas: {", ".join(campos_requeridos)}')
                return render(request, 'materias/alta_masiva_materia.html', {'form': form})

            anios_validos = [str(v) for v, _ in Materia.ANIO_CHOICES]
            dias_validos = [v for v, _ in Materia.DIA_CHOICES]
            horarios_validos = [v for v, _ in Materia.HORARIO_CHOICES]

            materias_creadas = 0
            materias_duplicadas = 0
            errores = []

            for numero_fila, fila in enumerate(reader, start=2):
                try:
                    nombre_materia = fila.get('Nombre materia', '').strip()
                    nombre_carrera = fila.get('Carrera', '').strip()

                    if not nombre_materia or not nombre_carrera:
                        errores.append(f'Fila {numero_fila}: Campos obligatorios faltantes (Nombre materia, Carrera)')
                        continue

                    try:
                        carrera_obj = Carrera.objects.get(nombre_carrera__iexact=nombre_carrera)
                    except Carrera.DoesNotExist:
                        errores.append(f'Fila {numero_fila}: Carrera no encontrada ({nombre_carrera})')
                        continue

                    profesor_obj = None
                    dni_profesor = fila.get('Profesor DNI', '').strip()
                    if dni_profesor:
                        try:
                            profesor_obj = Usuario.objects.get(dni=int(dni_profesor), rol='Profesor')
                        except (ValueError, Usuario.DoesNotExist):
                            errores.append(f'Fila {numero_fila}: Profesor no encontrado (DNI {dni_profesor})')
                            continue

                    anio = fila.get('Año', '').strip() or '1'
                    if anio not in anios_validos:
                        errores.append(f'Fila {numero_fila}: Año inválido. Opciones: {", ".join(anios_validos)}')
                        continue

                    if Materia(nombre_materia=nombre_materia, carrera=carrera_obj, anio=int(anio)).repetida():
                        materias_duplicadas += 1
                        continue

                    dia = fila.get('Día', '').strip() or 'Lunes'
                    if dia not in dias_validos:
                        errores.append(f'Fila {numero_fila}: Día inválido. Opciones: {", ".join(dias_validos)}')
                        continue

                    horario = fila.get('Horario', '').strip() or '12:00'
                    if horario not in horarios_validos:
                        errores.append(f'Fila {numero_fila}: Horario inválido. Opciones: {", ".join(horarios_validos)}')
                        continue

                    inscripcion_str = fila.get('Inscripcion abierta', '').strip().lower()
                    inscripcion_abierta = inscripcion_str in ['si', 'sí', 'true', '1']

                    Materia.objects.create(
                        nombre_materia=nombre_materia,
                        carrera=carrera_obj,
                        profesor=profesor_obj,
                        anio=int(anio),
                        dia=dia,
                        Horario=horario,
                        inscripcionAbierta=inscripcion_abierta,
                    )
                    materias_creadas += 1

                except IntegrityError as e:
                    errores.append(f'Fila {numero_fila}: Error de integridad - {str(e)}')
                except Exception as e:
                    errores.append(f'Fila {numero_fila}: Error inesperado - {str(e)}')

            if materias_creadas > 0 and not errores:
                messages.success(request, f'Se crearon {materias_creadas} materias exitosamente')
                return render(request, 'materias/exito_carga_masiva.html', {
                    'materias_creadas': materias_creadas,
                    'materias_duplicadas': materias_duplicadas,
                })
            elif materias_creadas > 0:
                messages.warning(request, f'Se crearon {materias_creadas} materias con algunas advertencias')
                return render(request, 'materias/warning_carga_masiva.html', {
                    'materias_creadas': materias_creadas,
                    'materias_duplicadas': materias_duplicadas,
                    'errores': errores[:20],
                })
            elif materias_duplicadas > 0 and not errores:
                messages.warning(request, f'{materias_duplicadas} materias ya existían en el sistema')
                return render(request, 'materias/warning_carga_masiva.html', {
                    'materias_creadas': 0,
                    'materias_duplicadas': materias_duplicadas,
                    'errores': [],
                })
            else:
                messages.error(request, 'No se pudieron crear materias')
                return render(request, 'materias/alta_masiva_materia.html', {
                    'form': form,
                    'errores': errores[:20],
                })

        except Exception as e:
            messages.error(request, f'Error procesando archivo: {str(e)}')
            return render(request, 'materias/alta_masiva_materia.html', {'form': form})

    else:
        form = ArchivoForm()

    return render(request, 'materias/alta_masiva_materia.html', {'form': form})
    return render(request, 'alta_masiva_materia.html') 
    
@capacidad_requerida('gestionar_materias')
def editar_materia(request, id):
    materia = get_object_or_404(Materia, id=id)
    
    if request.method == 'POST':
        form = MateriaForm(request.POST, instance=materia)
        if form.is_valid() and _guardar_materia(form):
            return redirect('exito_cambios_materia')
    else:
        form = MateriaForm(instance=materia)
        
    # Este return ahora ataja tanto el método GET inicial 
    # como los POST que hayan fallado en la validación
    return render(request, 'materias/editar_materia.html', {'form': form})

    
@capacidad_requerida('gestionar_materias')
def eliminar_materia(request, id):
    """Da de baja la materia (#270): sus cursadas, mesas y notas quedan intactas."""
    materia = get_object_or_404(Materia.objects.de_alta(), pk=id)
    if request.method == 'POST':
        _dar_de_baja_y_avisar(request, materia)
        return redirect('lista_materias_admin')
    return render(request, 'materias/eliminar_materia.html', {
        'materia': materia, 'descripcion': bajas.describir(materia), 'conserva': bajas.lo_que_conserva(materia),
    })

def eliminar_inscripcion_final(request, id):
    """Solo el personal que gestiona mesas puede dar de baja una inscripción a
    final. El estudiante no puede: una vez inscripto en una mesa, la baja
    queda a criterio de la institución. Con resultado cargado no se puede: es
    parte del acta (#270)."""
    final = get_object_or_404(InscripcionFinal.objects.de_alta(), pk=id)
    if not request.user.tiene_capacidad('gestionar_mesas'):
        return render(request, '403_forbidden.html', status=403)
    motivo_bloqueo = bajas.motivo_para_no_dar_de_baja(final, request)
    if request.method == 'POST' and not motivo_bloqueo and _dar_de_baja_y_avisar(request, final):
        return redirect('exito_final_eliminado_adm')
    return render(request, 'finales/eliminar_final_est.html', {
        'final': final, 'descripcion': bajas.describir(final), 'motivo_bloqueo': motivo_bloqueo,
    })


def _avisar_bajas(request, dados_de_baja, rechazados, singular, plural):
    """Mensajes de una baja de varios seleccionados."""
    if dados_de_baja:
        cantidad = len(dados_de_baja)
        messages.success(request, f'Se dio de baja {cantidad} {singular if cantidad == 1 else plural}. '
                                  'No se borró nada: se puede reactivar desde "Dados de baja".')
    for objeto, motivo in rechazados:
        messages.error(request, f'No se dio de baja {bajas.describir(objeto)}: {motivo}')


@capacidad_requerida('gestionar_materias')
def eliminar_materias_seleccionadas(request):
    """Da de baja las materias seleccionadas (#270)."""
    if request.method == 'POST':
        materias = Materia.objects.de_alta().filter(id__in=request.POST.getlist('materia_ids'))
        _avisar_bajas(request, *bajas.dar_de_baja_varios(request, materias), 'materia', 'materias')
    return redirect("lista_materias_admin")


@capacidad_requerida('abrir_inscripciones')
def abrir_materias_seleccionadas(request):
    if request.method == 'POST':
        materia_ids = request.POST.getlist('materia_ids')
        if len(materia_ids) > 0:
            Materia.objects.filter(id__in=materia_ids).update(inscripcionAbierta=True)
    return redirect(reverse_lazy('lista_materias_admin'))


@capacidad_requerida('abrir_inscripciones')
def cerrar_materias_seleccionadas(request):
    if request.method == 'POST':
        materia_ids = request.POST.getlist('materia_ids')
        if len(materia_ids) > 0:
            Materia.objects.filter(id__in=materia_ids).update(inscripcionAbierta=False)
    return redirect(reverse_lazy('lista_materias_admin'))


@capacidad_requerida('gestionar_mesas')
def eliminar_mesas_seleccionadas(request):
    """Da de baja las mesas seleccionadas (#270), salvo las que ya tienen
    resultados en el acta: esas quedan como están, con el motivo."""
    if request.method == 'POST':
        mesas = MesaFinal.objects.de_alta().filter(id__in=request.POST.getlist('mesa_ids')).select_related('materia')
        _avisar_bajas(request, *bajas.dar_de_baja_varios(request, mesas), 'mesa', 'mesas')
    return redirect('/mesas_lista')


@capacidad_requerida('gestionar_mesas')
def abrir_mesas_seleccionadas(request):
    if request.method == 'POST':
        mesa_ids = request.POST.getlist('mesa_ids')
        if len(mesa_ids) > 0:
            MesaFinal.objects.filter(id__in=mesa_ids).update(inscripcionAbierta=True)
    return redirect('/mesas_lista')


@capacidad_requerida('gestionar_mesas')
def cerrar_mesas_seleccionadas(request):
    if request.method == 'POST':
        mesa_ids = request.POST.getlist('mesa_ids')
        if len(mesa_ids) > 0:
            MesaFinal.objects.filter(id__in=mesa_ids).update(inscripcionAbierta=False)
    return redirect('/mesas_lista')

#def eliminar_inscripcion_materia(request, id):
#    materia = get_object_or_404(usuarios_materia, pk=id)
#    if request.user.id==materia.usuario_id and not request.user.is_staff and not request.user.is_superuser:
#        if request.method == 'POST':
#            materia.delete()
#            return redirect('exito_materia_eliminada_est')
#        return render(request, 'materias/eliminar_materia_est.html', {'materia': materia})
#    elif request.user.is_staff or request.user.is_superuser:
#        if request.method == 'POST':
#            materia.delete()
#            return redirect('exito_materia_eliminada_adm')
#        return render(request, 'materias/eliminar_materia_est.html', {'materia': materia})        
#    else:
#        return render(request,'403_forbidden.html')
    
def eliminar_inscripcion_materia(request, id):
    """
    Dar de baja una inscripción a materia es una acción administrativa: el
    alumno no puede autogestionarla, solo Preceptor, Directivo, Secretario o
    superuser (ver Usuario.puede_administrar). No se borra el registro: se
    marca estado=ABANDONO para que el historial académico quede intacto.

    Las inscripciones a final de esa materia que todavía no tienen resultado
    se dan de baja. Las que ya lo tienen quedan como están: antes se borraban
    todas, con las notas de final de intentos anteriores (#270).
    """
    materia = get_object_or_404(usuarios_materia, pk=id)
    if not request.user.puede_administrar():
        return render(request, '403_forbidden.html', status=403)
    if request.method == 'POST':
        with transaction.atomic():
            anuladas = InscripcionFinal.objects.de_alta().sin_resultado().filter(
                usuario=materia.usuario, llamado__materia=materia.materia,
            ).update(activo=False)
            estado_anterior = materia.get_estado_display()
            materia.estado = EstadoCursada.ABANDONO
            materia.save()
            registrar_auditoria(
                request, f'Dio de baja (abandono) a {materia.usuario.nombre_completo} de {materia.materia}',
                'usuarios_materia', materia.pk, valor_anterior=estado_anterior,
                valor_nuevo=f'{materia.get_estado_display()}. Inscripciones a final sin resultado dadas de baja: {anuladas}.',
            )
        return redirect('exito_materia_eliminada_adm')
    return render(request, 'materias/eliminar_materia_est.html', {'materia': materia})

def exito_materia_eliminada(request):
    return render(request, 'materias/exito_materia_eliminada.html')

def exito_materia_eliminada_adm(request):
    return render(request, 'materias/exito_materia_eliminada_adm.html')

def exito_materia_eliminada_est(request):
    return render(request, 'materias/exito_materia_eliminada_est.html')

def exito_final_eliminado_est(request):
    return render(request, 'finales/exito_final_eliminado_est.html')

def exito_final_eliminado_adm(request):
    return render(request, 'finales/exito_final_eliminado_adm.html')

@capacidad_requerida('ver_materias')
def ver_materias(request, id):
    materia = get_object_or_404(Materia, pk=id)
    return render(request, 'materias/ver_materia.html', {'materia': materia})

def cambiar_contraseña (request):
    if request.method == 'POST':
        
        username = User.objects.get(username='username')
        
        contraseña_nueva = request.POST['contraseña_nueva']
        
        username.set_password(contraseña_nueva)
        
        username.save()
        
        return HttpResponse('Su contraseña se cambio con exito')
    else : 
        return render(request, 'registration/change_password.html')  
    
  
def alta_estudiante(request):
        if request.method == 'POST' :
            form = EstudianteForm(request.POST)
            if form.is_valid():
                form.save()
                return redirect (request, 'alta_exitosa.html')
        else:
            form = EstudianteForm()
            return render(request, 'alta_estudiante.html', {'form': form})
        
@capacidad_requerida('abrir_inscripciones')
def inscribir_mesa_final(request):
    if request.method == 'POST':
        filtro_form = FiltroInscripcionForm(request.POST)
        if filtro_form.is_valid():
            estudiante = filtro_form.cleaned_data.get('estudiante')
            materia = filtro_form.cleaned_data.get('materia')
            # Agrega lógica para filtrar según estudiante y/o materia
            mesas_finales = MesaFinal.objects.filter(materia__nombre__icontains=materia,inscripcionfinal__usuario__nombre__icontains=estudiante)
        else:
            mesas_finales = MesaFinal.objects.all()
    else:
        filtro_form = FiltroInscripcionForm()
        mesas_finales = MesaFinal.objects.all()

    context = {'mesas_finales': mesas_finales, 'filtro_form': filtro_form}
    return render(request, 'finales/inscribir_mesa_final.html', context)

@capacidad_requerida('gestionar_mesas')
def tribunal_mesa(request, mesa_id):
    """Ver y asignar el tribunal (Presidente/Vocales) de una mesa de final."""
    mesa = get_object_or_404(MesaFinal, id=mesa_id)
    tribunal_activo = mesa.tribunal.filter(activo=True).select_related('docente')
    presidente = tribunal_activo.filter(rol=TribunalMesa.PRESIDENTE).first()
    vocales = list(tribunal_activo.filter(rol=TribunalMesa.VOCAL))

    if request.method == 'POST':
        docente = get_object_or_404(Usuario, id=request.POST.get('docente'), rol='Profesor', is_active=True)
        rol = request.POST.get('rol')

        if rol == TribunalMesa.PRESIDENTE and presidente:
            messages.error(request, 'Esta mesa ya tiene un presidente asignado; reemplazalo en vez de agregar otro.')
        elif rol == TribunalMesa.VOCAL and len(vocales) >= TribunalMesa.MAX_VOCALES_POR_MESA:
            messages.error(request, f'Esta mesa ya tiene {TribunalMesa.MAX_VOCALES_POR_MESA} vocales asignados; reemplazá uno en vez de agregar otro.')
        elif rol not in (TribunalMesa.PRESIDENTE, TribunalMesa.VOCAL):
            messages.error(request, 'Rol inválido.')
        else:
            TribunalMesa.objects.create(mesa=mesa, docente=docente, rol=rol)
            registrar_auditoria(
                request, f'Asignó a {docente.nombre_completo} como {rol} del tribunal de {mesa.materia} ({mesa.llamado:%d/%m/%Y})',
                'TribunalMesa', mesa.pk
            )
            messages.success(request, f'{docente.nombre_completo} fue asignado como {rol}.')
        return redirect('tribunal_mesa', mesa_id=mesa.id)

    context = {
        'mesa': mesa,
        'presidente': presidente,
        'vocales': vocales,
        'profesores': Usuario.obtener_profesores(),
        'max_vocales': TribunalMesa.MAX_VOCALES_POR_MESA,
    }
    return render(request, 'finales/tribunal_mesa.html', context)


@capacidad_requerida('gestionar_mesas')
def reemplazar_tribunal(request, tribunal_id):
    """Reemplazo urgente de un integrante del tribunal: no toca el acta, solo cambia quién figura activo."""
    actual = get_object_or_404(TribunalMesa, id=tribunal_id, activo=True)
    if request.method == 'POST':
        nuevo_docente = get_object_or_404(Usuario, id=request.POST.get('docente'), rol='Profesor', is_active=True)
        actual.activo = False
        actual.save()
        nuevo = TribunalMesa.objects.create(
            mesa=actual.mesa, docente=nuevo_docente, rol=actual.rol, reemplaza_a=actual
        )
        registrar_auditoria(
            request,
            f'Reemplazó a {actual.docente.nombre_completo} por {nuevo_docente.nombre_completo} como {actual.rol} '
            f'en el tribunal de {actual.mesa.materia} ({actual.mesa.llamado:%d/%m/%Y})',
            'TribunalMesa', nuevo.pk
        )
        messages.success(request, f'{actual.docente.nombre_completo} fue reemplazado por {nuevo_docente.nombre_completo}.')
    return redirect('tribunal_mesa', mesa_id=actual.mesa_id)


@capacidad_requerida('gestionar_mesas')
def quitar_tribunal(request, tribunal_id):
    """Saca a alguien del tribunal sin reemplazo (deja el puesto vacante)."""
    actual = get_object_or_404(TribunalMesa, id=tribunal_id, activo=True)
    if request.method == 'POST':
        actual.activo = False
        actual.save()
        registrar_auditoria(
            request,
            f'Quitó a {actual.docente.nombre_completo} del tribunal de {actual.mesa.materia} ({actual.mesa.llamado:%d/%m/%Y}) sin reemplazo',
            'TribunalMesa', actual.pk
        )
        messages.success(request, f'{actual.docente.nombre_completo} fue quitado del tribunal.')
    return redirect('tribunal_mesa', mesa_id=actual.mesa_id)


def acta_volante(request, final_id):
    """Genera el acta volante (planilla de examen) de una mesa de final, paginada de a 25 alumnos.

    La puede ver quien gestiona mesas (Directivo/Secretario/Preceptor) o el
    profesor de la materia de esta mesa en particular."""
    final = get_object_or_404(MesaFinal, id=final_id)
    if not request.user.is_authenticated or not request.user.puede_ver_acta_de(final):
        return render(request, '403_forbidden.html', status=403)
    pages = []
    finales_inscriptos = InscripcionFinal.objects.de_alta().filter(llamado=final_id).order_by('usuario__nombre_completo')
    tribunal_activo = final.tribunal.filter(activo=True).select_related('docente')
    presidente = tribunal_activo.filter(rol=TribunalMesa.PRESIDENTE).first()
    vocales = list(tribunal_activo.filter(rol=TribunalMesa.VOCAL))
    cant_inscriptos = finales_inscriptos.count()
    # Issue #201: totales de la nómina completa de la mesa (no por página),
    # igual que cant_inscriptos. Una inscripción sin nota ni ausente cargados
    # todavía (recién inscripto, acta sin cerrar) no cuenta en ninguno de los
    # tres: resumen() solo refleja resultados ya cargados.
    resumen = finales_inscriptos.aggregate(
        aprobados=Count('id', filter=Q(ausente=False, aprobada=True)),
        aplazados=Count('id', filter=Q(ausente=False, aprobada=False)),
        ausentes=Count('id', filter=Q(ausente=True)),
    )
    if cant_inscriptos <= 25:
        context = {
            'finales_inscriptos': finales_inscriptos,
            'final': final,
            'cant_inscriptos': cant_inscriptos,
            'resumen': resumen,
            'piso': 0,
            'presidente': presidente,
            'vocales': vocales,
        }
        return render(request, 'finales/acta_volante.html', context)
    else:
        for i in range(1, ceil(cant_inscriptos / 25) + 1):
            inscriptos = []
            for inscripto in range(25 * (i - 1), 25 * (i - 1) + 25):
                try:
                    inscriptos.append(finales_inscriptos[inscripto])
                except IndexError:
                    pass
            context = {
                'finales_inscriptos': inscriptos,
                'final': final,
                'cant_inscriptos': cant_inscriptos,
                'resumen': resumen,
                'piso': 25 * (i - 1),
                'presidente': presidente,
                'vocales': vocales,
            }
            html = render(request, 'finales/acta_volante.html', context).content.decode('utf-8')
            pages.append({
                'id': f'page_{i}',
                'title': f'Acta volante {i}: {final.materia}',
                'content': html
            })
        pages_json = dumps(pages)
        return render(request, 'finales/lista_acta_volante.html', {'pages_json': pages_json})

@capacidad_requerida('ver_materias')
def listar_usuarios_materia(request):
    usuarios_materia_data = usuarios_materia.objects.all()  # Recupera todos los registros de usuarios_materia
    context = {'usuarios_materia_data': usuarios_materia_data}
    return render(request, 'registration/ver_usuarios_materia.html', context)


# NOTA: la validación de inscripción a finales vive más abajo, en
# validar_inscripcion_final(). Acá había una segunda definición con el mismo
# nombre que Python descartaba (gana la última), y que además se comportaba
# distinto: ignoraba la modalidad Libre y bloqueaba a quien tuviera cualquier
# nota de final, incluso desaprobada. Se eliminó para que no se edite por error.



def inscribir_usuario(usuario, materia):
    # Verificar si ya existe una inscripción para este usuario y materia
    inscripcion, created = InscripcionFinal.objects.get_or_create(
        Usuario=usuario,
        Materia=materia,
        defaults={
            'Fecha_Inscripcion': timezone.now()
        }
    )
    
    if not created:
        # Si la inscripción ya existía, actualizamos la fecha de inscripción
        inscripcion.Fecha_Inscripcion = timezone.now()
        inscripcion.save()

@capacidad_requerida('cargar_notas', 'gestionar_mesas')
def cargar_nota_final(request, inscripcion_id):
    """Carga el resultado de un llamado a final: lo que el preceptor transcribe
    del acta en papel que firmó el tribunal (nota o ausente), junto con el
    número de acta y folio de esa mesa. El preceptor transcribe; no decide
    la nota, eso ya lo hizo el tribunal fuera del sistema.

    El decorador deja pasar a cualquiera de los dos grupos (cargar_notas:
    Preceptor/Profesor, o gestionar_mesas: Directivo/Secretario/Preceptor)
    porque esta vista sirve tanto para la carga original como para
    corregirla después (issue #204); el permiso exacto según cuál de las
    dos cosas sea se resuelve abajo, por `es_correccion`."""
    inscripcion = get_object_or_404(InscripcionFinal.objects.de_alta(), id=inscripcion_id)
    usuario_materia = get_object_or_404(usuarios_materia, usuario=inscripcion.usuario, materia=inscripcion.llamado.materia)
    mesa = inscripcion.llamado

    # Issue #204 (P-05): si ya había un resultado cargado, esto es una
    # corrección de un error de tipeo, no la carga original, y tiene su
    # propio permiso: solo quien administra (Directivo/Secretario/
    # Preceptor), ni siquiera el profesor de la materia que sí puede hacer
    # la carga original. La carga original sigue usando el permiso de
    # siempre (puede_cargar_notas_de).
    es_correccion = inscripcion.ausente or inscripcion.aprobada is not None
    if es_correccion:
        if not request.user.puede_administrar():
            return render(request, '403_forbidden.html', status=403)
    elif not request.user.puede_cargar_notas_de(inscripcion.llamado.materia):
        return render(request, '403_forbidden.html', status=403)

    if request.method == 'POST':
       form = NotaFinalForm(request.POST, es_correccion=es_correccion, fecha_llamado=mesa.llamado)
       if form.is_valid():
            nota_final = form.cleaned_data['nota_final']
            ausente = form.cleaned_data['ausente']
            numero_acta = form.cleaned_data['numero_acta']
            folio = form.cleaned_data['folio']
            motivo_correccion = form.cleaned_data['motivo_correccion']

            valor_anterior = (
                'ausente' if inscripcion.ausente
                else f'nota {inscripcion.nota}' if inscripcion.nota is not None
                else 'sin cargar'
            )

            inscripcion.ausente = ausente
            if ausente:
                inscripcion.nota = None
                inscripcion.aprobada = False
                detalle = 'ausente'
            else:
                inscripcion.nota = nota_final
                inscripcion.aprobada = nota_final >= 4
                usuario_materia.nota_final = nota_final
                usuario_materia.aprobada = nota_final >= 4
                usuario_materia.save()
                detalle = f'nota {nota_final}'
            inscripcion.save()

            if numero_acta:
                mesa.numero_acta = numero_acta
            if folio:
                mesa.folio = folio
            if numero_acta or folio:
                mesa.save()

            if es_correccion:
                accion = (
                    f'Corrigió el resultado de {inscripcion.usuario.nombre_completo} en {inscripcion.llamado.materia} '
                    f'({valor_anterior} → {detalle}), acta {mesa.numero_acta or "s/n"} folio {mesa.folio or "s/n"}. '
                    f'Motivo: {motivo_correccion}'
                )
            else:
                accion = (
                    f'Cargó resultado ({detalle}) a {inscripcion.usuario.nombre_completo} en {inscripcion.llamado.materia}, '
                    f'acta {mesa.numero_acta or "s/n"} folio {mesa.folio or "s/n"}'
                )
            registrar_auditoria(
                request, accion, 'InscripcionFinal', inscripcion.pk,
                valor_anterior=valor_anterior, valor_nuevo=detalle,
                motivo=motivo_correccion if es_correccion else '',
            )
            messages.success(
                request,
                f'Resultado {"corregido" if es_correccion else "cargado"} correctamente: {detalle}'
            )
            return redirect('/listaFinalesAdm')  # Ajusta esto a tu URL de redirección
    else:
        form = NotaFinalForm(
            initial={'numero_acta': mesa.numero_acta, 'folio': mesa.folio}, es_correccion=es_correccion,
            fecha_llamado=mesa.llamado,
        )

    context = {
        'form': form,
        'inscripcion': inscripcion,
        'usuario_materia': usuario_materia,
        'mesa': mesa,
        'es_correccion': es_correccion,
        'mesa_futura': mesa.llamado > timezone.now(),
    }
    return render(request, 'finales/cargar_nota.html', context)

@capacidad_requerida('cargar_notas')
def cargar_nota_cursada(request, id):
    usuario_materia = get_object_or_404(usuarios_materia, id=id)

    if not request.user.puede_cargar_notas_de(usuario_materia.materia):
        return render(request, '403_forbidden.html', status=403)

    if request.method == 'POST':
        form = NotaCursadaForm(request.POST)
        if form.is_valid():
            nota_cursada = form.cleaned_data['nota_cursada']
            anterior = usuario_materia.nota_cursada
            usuario_materia.nota_cursada = nota_cursada
            usuario_materia.save()

            registrar_auditoria(
                request, f'Cargó nota de cursada {nota_cursada} a {usuario_materia.usuario.nombre_completo} en {usuario_materia.materia}',
                'usuarios_materia', usuario_materia.pk,
                valor_anterior=_describir_notas({'nota_cursada': anterior}),
                valor_nuevo=_describir_notas({'nota_cursada': nota_cursada}),
            )
            messages.success(request, f'Nota de cursada cargada correctamente: {nota_cursada}')
            return redirect('/listaMateriasAdm')  # Ajusta esto a tu URL de redirección
    else:
        form = NotaCursadaForm()

    context = {
        'form': form,
        'usuarios_materia': usuario_materia,
    }
    return render(request, 'materias/cargar_nota.html', context)

@capacidad_requerida('cargar_notas')
def editar_notas(request, id):
    usuario_materia = get_object_or_404(usuarios_materia, id=id)

    if not request.user.puede_cargar_notas_de(usuario_materia.materia):
        return render(request, '403_forbidden.html', status=403)

    if request.method == 'POST':
        anteriores = {campo: getattr(usuario_materia, campo) for campo in NotaCursadaForm.Meta.fields}
        form = NotaCursadaForm(request.POST, instance=usuario_materia)
        if form.is_valid():
            form.save()
            nuevas = {campo: getattr(usuario_materia, campo) for campo in NotaCursadaForm.Meta.fields}
            registrar_auditoria(
                request, f'Editó las notas de {usuario_materia.usuario.nombre_completo} en {usuario_materia.materia}',
                'usuarios_materia', usuario_materia.pk,
                valor_anterior=_describir_notas(anteriores), valor_nuevo=_describir_notas(nuevas),
            )
            messages.success(request, 'Las notas han sido actualizadas correctamente.')
            return redirect('/listaMateriasAdm/')
        else:
            # Agregar mensajes de error específicos
            for field, errors in form.errors.items():
                for error in errors:
                    if field == '__all__':  # Errores generales del formulario
                        messages.error(request, error)
                    else:
                        field_name = form.fields[field].label or field
                        messages.error(request, f'{field_name}: {error}')
    else:
        form = NotaCursadaForm(instance=usuario_materia)
    
    context = {
        'form': form,
        'usuarios_materia': usuario_materia,  # Cambiar el nombre de la variable para que coincida con el template
    }
    return render(request, 'materias/cargar_nota.html', context)



@capacidad_requerida('gestionar_usuarios')
def eliminar_usuarios(request):
    if request.method == 'POST':
        # Eliminar múltiples usuarios seleccionados
        usuarios_ids = request.POST.getlist('usuarios_ids')
        
        # Verificar que no se elimine a sí mismo
        if str(request.user.id) in usuarios_ids:
            messages.error(request, "No puedes eliminar tu propio usuario.")
            return redirect('list_user')
        
        # Verificar que se hayan seleccionado usuarios
        if len(usuarios_ids) > 0:
            # Se dan de baja, no se borran (#270): no pueden entrar, pero sus
            # cursadas, notas e inscripciones quedan intactas.
            usuarios = Usuario.objects.filter(id__in=usuarios_ids, is_active=True)
            _avisar_bajas(request, *bajas.dar_de_baja_varios(request, usuarios), 'usuario', 'usuarios')
        else:
            messages.warning(request, 'No se seleccionaron usuarios para dar de baja.')

    return redirect('list_user')

@rol_requerido('Directivo', 'Secretario')
def blanquear_password(request, usuario_id):
    """Restablece la contraseña de un usuario a una generada al azar. Solo Directivo, Secretario o super admin."""
    usuario = get_object_or_404(Usuario, id=usuario_id)
    if not request.user.puede_gestionar_a(usuario):
        return render(request, '403_forbidden.html', status=403)
    if request.method == 'POST':
        password_nueva = generar_password_aleatoria()
        usuario.set_password(password_nueva)
        usuario.first_login = True
        usuario.save()
        identificador = usuario.nombre_completo or usuario.dni
        registrar_auditoria(request, f'Blanqueó la contraseña de {identificador}', 'Usuario', usuario.pk)
        # Se muestra en esta misma pantalla (no se redirige): es la única vez
        # que esta contraseña va a estar visible en algún lado.
        return render(request, 'registration/blanquear_password.html', {
            'usuario': usuario, 'password_nueva': password_nueva,
        })
    return render(request, 'registration/blanquear_password.html', {'usuario': usuario})

@capacidad_requerida('gestionar_mesas')
def inscribir_final(request):
    """Vista AJAX para realizar la inscripción al final"""
    usuario_id = request.POST.get('usuario')
    llamado_id = request.POST.get('llamado')
    excepcional = request.POST.get('excepcional') == 'true'

    if not usuario_id or not llamado_id:
        return JsonResponse({
            'status': 'error',
            'message': 'Datos incompletos'
        })

    try:
        usuario = get_object_or_404(Usuario, id=usuario_id, is_active=True)
        mesa_final = get_object_or_404(MesaFinal.objects.de_alta(), id=llamado_id, materia__activo=True)

        # Verificar que el usuario sea estudiante
        if usuario.rol != 'Estudiante':
            return JsonResponse({
                'status': 'error',
                'message': 'Solo los estudiantes pueden inscribirse'
            })

        # Ventana normal de inscripción, o excepcional si está pedida y todavía
        # faltan los días mínimos para el examen (ver MesaFinal.LIMITE_DIAS_EXCEPCION).
        if excepcional:
            if not mesa_final.inscripcion_excepcional_vigente():
                return JsonResponse({
                    'status': 'error',
                    'message': f'La inscripción excepcional ya no está disponible: faltan menos de {MesaFinal.LIMITE_DIAS_EXCEPCION} días para el examen'
                })
        elif not mesa_final.inscripcion_vigente():
            return JsonResponse({
                'status': 'error',
                'message': 'La inscripción para esta mesa está cerrada'
            })

        # Verificar que no tenga ya una inscripción pendiente (sin resultado
        # todavía) a otra mesa de esta materia. Una vez cargado el resultado
        # (nota o ausente) deja de contar acá: si le quedan oportunidades,
        # puede volver a anotarse (ver validar_inscripcion_final más abajo).
        # #309: mismo criterio que finales_con_requisitos (un Ausente no cuenta como abierta).
        if InscripcionFinal.objects.de_alta().sin_resultado().filter(
            usuario=usuario,
            llamado__materia=mesa_final.materia,
        ).exists():
            return JsonResponse({
                'status': 'error',
                'message': f'{usuario.nombre_completo} ya está inscripto en una mesa de {mesa_final.materia.nombre_materia}'
            })
        
        # Verificar que esté inscripto en la materia
        try:
            inscripcion_materia = usuarios_materia.objects.get(
                usuario=usuario,
                materia=mesa_final.materia
            )
        except usuarios_materia.DoesNotExist:
            return JsonResponse({
                'status': 'error',
                'message': f'{usuario.nombre_completo} no está inscripto en {mesa_final.materia.nombre_materia}'
            })
        
        # Verificar cursada aprobada, correlativas y tope de oportunidades
        # (no reimplementar acá: puede_rendir() centraliza toda la regla).
        puede, motivo_rendir = correlativas.puede_rendir(usuario_id, mesa_final.materia.id)
        if not puede:
            return JsonResponse({
                'status': 'error',
                'message': motivo_rendir or f'{usuario.nombre_completo} no cumple con los requisitos de correlativas'
            })
        
        # Verificar que no tenga final aprobado
        if inscripcion_materia.nota_final is not None and inscripcion_materia.nota_final >= 4:
            return JsonResponse({
                'status': 'error',
                'message': f'{usuario.nombre_completo} ya aprobó esta materia con nota {inscripcion_materia.nota_final}'
            })
        
        # Crear la inscripción
        inscripcion = InscripcionFinal.objects.create(
            usuario=usuario,
            llamado=mesa_final
        )
        prefijo = 'Inscripción EXCEPCIONAL: inscribió' if excepcional else 'Inscribió'
        registrar_auditoria(
            request, f'{prefijo} a {usuario.nombre_completo} a la mesa de {mesa_final.materia} del {mesa_final.llamado:%d/%m/%Y}',
            'InscripcionFinal', inscripcion.pk
        )

        return JsonResponse({
            'status': 'success',
            'message': f'{usuario.nombre_completo} se inscribió correctamente al final de {mesa_final.materia.nombre_materia}'
        })
        
    except Exception as e:
        return JsonResponse({
            'status': 'error',
            'message': f'Error al procesar la inscripción: {str(e)}'
        })

    return JsonResponse({'status': 'error', 'message': 'Método no permitido'})

def validar_inscripcion_final(usuario_id, materia_id):
    """
    Valida si un usuario puede inscribirse al final de una materia.
    Retorna True si puede inscribirse, False si no.
    """
    try:
        usuario_materia_instance = usuarios_materia.objects.get(
            usuario_id=usuario_id,
            materia_id=materia_id
        )
    except usuarios_materia.DoesNotExist:
        return False

    # Cursada aprobada de esta materia + final aprobado de cada correlativa
    # (ver inscripcionFinales/correlativas.py). No reimplementar la regla acá:
    # puede_rendir ya centraliza la nota mínima de cursada (>= 4, o Libre).
    puede, _motivo = correlativas.puede_rendir(usuario_id, materia_id)
    return puede

class FirstLoginPasswordChangeView(LoginRequiredMixin, FormView):
    form_class = SetPasswordForm
    template_name = 'registration/first_login_password_change.html'
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs
    
    def get_success_url(self):
        return '/change_password_first/done/'
    
    def form_valid(self, form):
        # Cambiar la contraseña sin pedir la anterior
        form.save()
        
        # Marcar que ya no es primer login
        self.request.user.first_login = False
        self.request.user.save()
        
        # Mantener la sesión activa después del cambio (no re-loguear con
        # login(): con AXES_... + ModelBackend hay dos backends configurados,
        # y el user de la sesión no trae `.backend` seteado -> ValueError).
        update_session_auth_hash(self.request, self.request.user)
        
        messages.success(self.request, 'Contraseña cambiada exitosamente. Ya puedes usar el sistema normalmente.')
        return super().form_valid(form)
    
def first_login_password_change_done(request):
    return render(request, 'registration/first_login_success.html')

@capacidad_requerida('ver_reportes')
def imprimir_mesas_finales_pdf(request):
    """
    Genera un PDF con el listado de mesas de finales vigentes
    Compatible con Vercel y ambientes serverless
    """
    try:
        # Crear el PDF en memoria
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer, 
            pagesize=A4,
            rightMargin=30,
            leftMargin=30,
            topMargin=30,
            bottomMargin=30
        )
        
        # Lista para almacenar elementos del PDF
        elements = []
        
        # Estilos
        styles = getSampleStyleSheet()
        
        # Estilo personalizado para el título
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=22,
            textColor=colors.HexColor('#0D2033'),
            spaceAfter=20,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold'
        )
        
        # Estilo para subtítulo
        subtitle_style = ParagraphStyle(
            'Subtitle',
            parent=styles['Normal'],
            fontSize=12,
            textColor=colors.HexColor('#64748b'),
            spaceAfter=30,
            alignment=TA_CENTER,
            fontName='Helvetica'
        )
        
        # Título principal
        elements.append(Paragraph("MESAS DE EXÁMENES FINALES", title_style))
        inst_style = ParagraphStyle(
            'Inst', parent=styles['Normal'], fontSize=12,
            textColor=colors.HexColor('#3E9BD6'), spaceAfter=2,
            alignment=TA_CENTER, fontName='Helvetica-Bold'
        )
        elements.append(Paragraph("ISFDyT N°210 · La Plata", inst_style))
        
        # Fecha de generación
        fecha_actual = now().strftime('%d/%m/%Y %H:%M')
        elements.append(Paragraph(f"Generado el: {fecha_actual}", subtitle_style))
        
        elements.append(Spacer(1, 0.2*inch))
        
        # Obtener mesas finales vigentes
        mesas = MesaFinal.objects.select_related(
            'materia', 
            'materia__carrera',
            'materia__profesor'
        ).de_alta().filter(vigente=True, materia__activo=True).order_by('llamado', 'materia__nombre_materia')
        
        if not mesas.exists():
            # Si no hay mesas, mostrar mensaje
            no_mesas_style = ParagraphStyle(
                'NoMesas',
                parent=styles['Normal'],
                fontSize=14,
                textColor=colors.HexColor('#e74c3c'),
                alignment=TA_CENTER
            )
            elements.append(Paragraph("No hay mesas de finales vigentes en este momento", no_mesas_style))
        else:
            # Crear encabezados de la tabla
            data = [['Materia', 'Carrera', 'Fecha', 'Horario', 'Profesor', 'Inscripción']]

            cell_style = ParagraphStyle(
                'CeldaCartel', parent=styles['Normal'], fontSize=9, leading=11,
                textColor=colors.black, alignment=TA_CENTER, fontName='Helvetica'
            )
            
            # Agregar datos de cada mesa
            for mesa in mesas:
                # Determinar estado de inscripción
                inscripcion = "✓ Abierta" if mesa.inscripcionAbierta else "✗ Cerrada"
                
                # Obtener nombre del profesor
                profesor = mesa.materia.profesor.nombre_completo if mesa.materia.profesor and mesa.materia.profesor.nombre_completo else '-'
                
                # Obtener nombre de carrera
                carrera = mesa.materia.carrera.nombre_carrera if mesa.materia.carrera else '-'
                
                data.append([
                    Paragraph(mesa.materia.nombre_materia, cell_style),
                    Paragraph(carrera, cell_style),
                    Paragraph(mesa.llamado.strftime('%d/%m/%Y'), cell_style),
                    Paragraph(mesa.llamado.strftime('%H:%M'), cell_style),
                    Paragraph(profesor, cell_style),
                    Paragraph(inscripcion, cell_style),
                ])
            
            # Crear tabla con anchos de columna personalizados
            table = Table(data, colWidths=[
                1.7*inch,   # Materia
                1.85*inch,  # Carrera
                0.85*inch,  # Fecha
                0.7*inch,   # Horario
                1.35*inch,  # Profesor
                0.85*inch   # Inscripción
            ])
            
            # Aplicar estilos a la tabla
            table.setStyle(TableStyle([
                # Estilo del encabezado
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0D2033')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 11),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                ('TOPPADDING', (0, 0), (-1, 0), 12),
                
                # Estilo del cuerpo
                ('BACKGROUND', (0, 1), (-1, -1), colors.white),
                ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
                ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
                ('FONTSIZE', (0, 1), (-1, -1), 9),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cbd5e1')),
                ('LINEBELOW', (0, 0), (-1, 0), 2, colors.HexColor('#3E9BD6')),
                
                # Alternancia de colores en filas
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#EEF3F8')]),
                
                # Padding
                ('TOPPADDING', (0, 1), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
            ]))
            
            elements.append(table)
            
            # Agregar espacio y pie de página
            elements.append(Spacer(1, 0.5*inch))
            
            footer_style = ParagraphStyle(
                'Footer',
                parent=styles['Normal'],
                fontSize=9,
                textColor=colors.HexColor('#94a3b8'),
                alignment=TA_CENTER
            )
            
            total_mesas = mesas.count()
            elements.append(Paragraph(f"Total de mesas: {total_mesas}", footer_style))
        
        # Construir el PDF
        doc.build(elements)
        
        # Obtener el contenido del PDF
        pdf = buffer.getvalue()
        buffer.close()
        
        # Crear respuesta HTTP con el PDF
        response = HttpResponse(content_type='application/pdf')
        response['Content-Disposition'] = 'inline; filename="mesas_finales.pdf"'
        response.write(pdf)
        
        return response
        
    except Exception:
        # El detalle va al log del servidor; al usuario no se le muestra la
        # excepción, que puede traer rutas o datos internos.
        logger.exception('No se pudo generar el PDF de mesas de finales')
        return HttpResponse('No se pudo generar el PDF. Probá de nuevo más tarde.', status=500)
    
    
def render_to_pdf(template_src, context_dict={}):
    """
    Función auxiliar para convertir HTML a PDF
    """
    template = render_to_string(template_src, context_dict)
    result = BytesIO()
    pdf = pisa.pisaDocument(BytesIO(template.encode("UTF-8")), result)
    if not pdf.err:
        return HttpResponse(result.getvalue(), content_type='application/pdf')
    return None

def numero_a_letras(numero):
    """
    Convierte un número decimal a su representación en letras en español
    """
    unidades = ['', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve']
    decenas = ['', '', 'veinte', 'treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa']
    especiales = ['diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciséis', 'diecisiete', 'dieciocho', 'diecinueve']
    
    partes = str(numero).split('.')
    parte_entera = int(partes[0])
    parte_decimal = int(partes[1]) if len(partes) > 1 else 0
    
    if parte_entera == 0:
        texto_entero = 'cero'
    elif parte_entera == 100:
        texto_entero = 'cien'
    elif parte_entera < 10:
        texto_entero = unidades[parte_entera]
    elif parte_entera < 20:
        texto_entero = especiales[parte_entera - 10]
    elif parte_entera < 30:
        if parte_entera == 20:
            texto_entero = 'veinte'
        else:
            texto_entero = 'veinti' + unidades[parte_entera - 20]
    elif parte_entera < 100:
        decena = parte_entera // 10
        unidad = parte_entera % 10
        if unidad == 0:
            texto_entero = decenas[decena]
        else:
            texto_entero = decenas[decena] + ' y ' + unidades[unidad]
    else:
        texto_entero = str(parte_entera)
    
    if parte_decimal < 10:
        texto_decimal = 'cero ' + unidades[parte_decimal] if parte_decimal > 0 else 'cero'
    elif parte_decimal < 20:
        texto_decimal = especiales[parte_decimal - 10]
    elif parte_decimal < 30:
        if parte_decimal == 20:
            texto_decimal = 'veinte'
        else:
            texto_decimal = 'veinti' + unidades[parte_decimal - 20]
    elif parte_decimal < 100:
        decena = parte_decimal // 10
        unidad = parte_decimal % 10
        if unidad == 0:
            texto_decimal = decenas[decena]
        else:
            texto_decimal = decenas[decena] + ' y ' + unidades[unidad]
    else:
        texto_decimal = str(parte_decimal)
    
    resultado = texto_entero.capitalize() + ' con ' + texto_decimal.capitalize()
    return resultado


@login_required
def reporte_estudiante_descarga(request, usuario_id):
    """
    Descarga la constancia académica del estudiante en PDF.

    El PDF se arma dentro del sistema (inscripcionFinales/constancia_pdf.py):
    los datos del estudiante no salen hacia ningún servicio externo (SEC-08).
    """
    usuario = get_object_or_404(Usuario, id=usuario_id)
    if not request.user.is_authenticated or not request.user.puede_ver_reporte_de(usuario):
        return render(request, '403_forbidden.html', status=403)

    if not usuario.es_estudiante():
        return HttpResponse("Este reporte solo está disponible para estudiantes", status=403)

    try:
        pdf = generar_constancia_pdf(obtener_contexto_reporte(usuario))
    except Exception:
        logger.exception('No se pudo generar la constancia del usuario %s', usuario.id)
        return HttpResponse("Error al generar el PDF", status=500)

    # Solo ASCII en el nombre del archivo: el encabezado HTTP no admite tildes ni comillas.
    nombre = re.sub(r'[^A-Za-z0-9_-]+', '_', _sin_acentos(usuario.nombre_completo or f'estudiante_{usuario.id}'))
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="constancia_{nombre.strip("_")}.pdf"'
    return response


NUMEROS_EN_LETRAS_NOTA = {
    10: "Diez", 9: "Nueve", 8: "Ocho", 7: "Siete", 6: "Seis",
    5: "Cinco", 4: "Cuatro", 3: "Tres", 2: "Dos", 1: "Uno",
}


def obtener_contexto_reporte(usuario):
    """
    Contexto de la constancia/reporte de un estudiante: sus materias reales
    (de las carreras en las que está inscripto), notas y porcentaje de
    avance. Antes esto usaba una lista de materias y un nombre de carrera
    hardcodeados (de una tecnicatura en particular), así que cualquier
    estudiante de otra carrera recibía una constancia con materias que no
    eran las suyas.
    """
    carreras = list(usuario.carrera.all())
    # Una materia dada de baja (#270) solo figura si el alumno la cursó: es
    # parte de su historial, pero no cuenta para el avance si nunca la tuvo.
    materias = Materia.objects.filter(carrera__in=carreras).filter(
        Q(activo=True) | Q(usuarios_materia__usuario=usuario)
    ).distinct().order_by('anio', 'nombre_materia')
    inscripciones = {
        um.materia_id: um
        for um in usuarios_materia.objects.filter(usuario=usuario, materia__in=materias)
    }

    materias_por_anio = {}
    total_materias = 0
    materias_aprobadas = 0

    for materia in materias:
        total_materias += 1
        inscripcion = inscripciones.get(materia.id)

        nota_cursada = calif_cursada = nota_final = calif_final = "-"
        fecha_cursada = "-"

        if inscripcion:
            if inscripcion.nota_cursada is not None:
                nota_cursada = int(float(inscripcion.nota_cursada))
                calif_cursada = NUMEROS_EN_LETRAS_NOTA.get(nota_cursada, "-")
            if inscripcion.nota_final is not None:
                nota_final = int(float(inscripcion.nota_final))
                calif_final = NUMEROS_EN_LETRAS_NOTA.get(nota_final, "-")
            if inscripcion.ciclo_lectivo:
                fecha_cursada = str(inscripcion.ciclo_lectivo)

        if correlativas.tiene_final_aprobado(inscripcion):
            materias_aprobadas += 1

        materias_por_anio.setdefault(materia.anio, []).append({
            'nombre': materia.nombre_materia,
            'nota_cursada': nota_cursada,
            'nota_final': nota_final,
            'calif_cursada': calif_cursada,
            'calif_final': calif_final,
            'fecha': fecha_cursada,
        })

    porcentaje_aprobadas = round((materias_aprobadas / total_materias * 100), 2) if total_materias > 0 else 0
    porcentaje_en_letras = numero_a_letras(porcentaje_aprobadas)

    return {
        'usuario': usuario,
        'nombre_carrera': ' y '.join(c.nombre_carrera for c in carreras) if carreras else None,
        'resolucion_carrera': ', '.join(c.num_resolucion for c in carreras if c.num_resolucion),
        'materias_por_anio': materias_por_anio,
        'fecha_actual': now().strftime('%d/%m/%Y'),
        'total_materias': total_materias,
        'materias_aprobadas': materias_aprobadas,
        'porcentaje_aprobadas': porcentaje_aprobadas,
        'porcentaje_en_letras': porcentaje_en_letras
    }



# ========== RECUPERACIÓN DE CONTRASEÑA ==========
class PasswordResetQueAvisa(PasswordResetForm):
    """Como el de Django, pero deja saber si el envío falló (#283).

    Django atrapa el error para no revelar qué cuentas existen. Acá ya se le
    dice a quien pide la recuperación si su DNI tiene cuenta, así que no hay
    nada que ocultar, y es mejor avisarle que decirle que el correo salió. El
    error se sigue anotando igual, para que quede en Vercel → Logs.
    """
    envio_fallo = False

    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email,
                  html_email_template_name=None):
        asunto = ''.join(loader.render_to_string(subject_template_name, context).splitlines())
        mensaje = EmailMultiAlternatives(asunto, loader.render_to_string(email_template_name, context),
                                         from_email, [to_email])
        if html_email_template_name is not None:
            mensaje.attach_alternative(loader.render_to_string(html_email_template_name, context), 'text/html')
        try:
            mensaje.send()
        except Exception:
            self.envio_fallo = True
            logging.getLogger('django.contrib.auth').exception(
                'Failed to send password reset email to %s', context['user'].pk)


def enmascarar_email(email):
    """'prueba@gmail.com' -> 'pr•••@gmail.com': alcanza para reconocerlo sin mostrarlo entero."""
    usuario, _, dominio = email.partition('@')
    return f'{usuario[:2] if len(usuario) > 2 else usuario[:1]}•••@{dominio}'


MOTIVO_PRECEPTORIA = 'Pedí el blanqueo de la contraseña en Preceptoría o Secretaría.'


def _ip_cliente(request):
    """IP de quien hace el pedido. Detrás del proxy de Vercel, la que informa él."""
    if settings.CONFIAR_EN_IP_DEL_PROXY:
        ip = (request.META.get('HTTP_X_REAL_IP') or '').strip()
        try:
            return str(ipaddress.ip_address(ip))
        except ValueError:
            pass
    return request.META.get('REMOTE_ADDR') or '0.0.0.0'


def _limite_recuperacion_superado(ip):
    """True si esta IP ya hizo el máximo de pedidos permitidos en la ventana (#294)."""
    desde = timezone.now() - timedelta(minutes=settings.RECUPERAR_PASSWORD_VENTANA_MINUTOS)
    IntentoRecuperacion.objects.filter(creado__lt=desde).delete()
    return IntentoRecuperacion.objects.filter(ip=ip).count() >= settings.RECUPERAR_PASSWORD_LIMITE


def recuperar_password(request):
    """
    El login es por DNI (no por email, ver CustomLoginView), así que acá
    también se pide el DNI. Si esa cuenta tiene un email cargado, se manda el
    link de siempre (token de un solo uso, vía PasswordResetForm) y la
    pantalla siguiente dice a qué email, parcialmente oculto.

    Desde la #283 el campo avisa si no hay cuenta con ese DNI, si no tiene
    email o si está dada de baja: antes se mostraba la misma pantalla en todos
    los casos para no revelar qué DNIs están registrados, y quien la usaba no
    sabía si el correo había salido. Sin email, el camino es que Preceptoría o
    Secretaría blanquee la contraseña (ver blanquear_password).
    """
    if request.method != 'POST':
        return render(request, 'registration/recuperar_pass.html')

    ip = _ip_cliente(request)
    if _limite_recuperacion_superado(ip):
        logger.warning('Recuperar contraseña: la IP %s pasó el límite de pedidos.', ip)
        error = (f'Hiciste muchos pedidos seguidos. Esperá {settings.RECUPERAR_PASSWORD_VENTANA_MINUTOS} '
                 f'minutos y probá de nuevo, o pedí el blanqueo de la contraseña en Preceptoría o Secretaría.')
        return render(request, 'registration/recuperar_pass.html', {'error': error}, status=429)
    IntentoRecuperacion.objects.create(ip=ip)

    # Se acepta con puntos o espacios: "30.111.222" es el mismo DNI
    dni = re.sub(r'[\s.]', '', request.POST.get('dni') or '')
    usuario = Usuario.objects.filter(dni=dni).first() if dni else None
    if not dni:
        error = 'Ingresá tu DNI.'
    elif usuario is None:
        error = 'No hay ninguna cuenta con ese DNI. Revisá que esté bien escrito.'
    elif not usuario.is_active:
        error = f'La cuenta con ese DNI está dada de baja. {MOTIVO_PRECEPTORIA}'
    elif not usuario.email:
        error = f'Tu cuenta no tiene un email cargado. {MOTIVO_PRECEPTORIA}'
    elif not usuario.has_usable_password():
        error = f'Tu cuenta no puede recuperar la contraseña por correo. {MOTIVO_PRECEPTORIA}'
    else:
        form = PasswordResetQueAvisa(data={'email': usuario.email})
        form.is_valid()
        form.save(
            request=request,
            use_https=request.is_secure(),
            email_template_name='registration/password_reset_email.html',
            html_email_template_name='registration/password_reset_email_html.html',
            extra_email_context={'nombre_completo': usuario.nombre_completo},
        )
        if not form.envio_fallo:
            request.session['recuperar_email'] = enmascarar_email(usuario.email)
            return redirect('password_reset_done')
        error = ('No pudimos mandar el correo en este momento. Probá de nuevo en un rato o pedí el blanqueo '
                 'de la contraseña en Preceptoría o Secretaría.')
    return render(request, 'registration/recuperar_pass.html', {'error': error, 'dni': dni})


class CustomPasswordResetDoneView(PasswordResetDoneView):
    template_name = 'registration/password_reset_done.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # A qué email se mandó: lo deja recuperar_password, y se muestra una sola vez
        context['email'] = self.request.session.pop('recuperar_email', None)
        context['dias_link'] = max(1, settings.PASSWORD_RESET_TIMEOUT // 86400)
        return context

class CustomPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = 'registration/password_reset_confirm.html'
    form_class = ElegirPasswordForm
    success_url = reverse_lazy('password_reset_complete')

class CustomPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = 'registration/password_reset_complete.html'

@login_required
def reporte_estudiante_html(request, usuario_id):
    """
    Vista HTML del reporte para previsualización
    """
    usuario = get_object_or_404(Usuario, id=usuario_id)
    if not request.user.is_authenticated or not request.user.puede_ver_reporte_de(usuario):
        return render(request, '403_forbidden.html', status=403)
    
    if not usuario.es_estudiante():
        return HttpResponse("Este reporte solo está disponible para estudiantes", status=403)
    
    context = obtener_contexto_reporte(usuario)
    
    return render(request, 'reportes/constancia_estudiante.html', context)
@capacidad_requerida('gestionar_mesas')
def obtener_finales_estudiante(request):
    """
    Vista AJAX para la inscripción manual: finales a los que un estudiante
    puede inscribirse, más los que solo le faltan por la ventana de
    inscripción cerrada (marcados 'excepcional', ver MesaFinal.inscripcion_excepcional_vigente).
    """
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'message': 'Método no permitido'})

    estudiante_id = request.GET.get('estudiante_id')
    if not estudiante_id:
        return JsonResponse({'status': 'error', 'message': 'ID de estudiante requerido'})

    estudiante = get_object_or_404(Usuario, id=estudiante_id)
    if estudiante.rol != 'Estudiante':
        return JsonResponse({'status': 'error', 'message': 'El usuario no es un estudiante'})

    inscripciones_por_materia = {
        um.materia_id: um for um in usuarios_materia.objects.filter(usuario=estudiante)
    }

    finales_disponibles = []
    for item in correlativas.finales_con_requisitos(estudiante):
        mesa = item['mesa']
        if item['disponible']:
            excepcional = False
        elif item['motivo'] == correlativas.MOTIVO_INSCRIPCION_CERRADA and mesa.inscripcion_excepcional_vigente():
            excepcional = True
        else:
            continue

        inscripcion_materia = inscripciones_por_materia.get(mesa.materia_id)
        finales_disponibles.append({
            'id': mesa.id,
            'materia': mesa.materia.nombre_materia,
            'fecha_llamado': mesa.llamado.strftime('%d/%m/%Y %H:%M'),
            'nota_cursada': (inscripcion_materia.nota_cursada if inscripcion_materia else None) or 'Libre',
            'modalidad': (inscripcion_materia.modalidad if inscripcion_materia else None) or 'Regular',
            'excepcional': excepcional,
        })

    return JsonResponse({'status': 'success', 'finales': finales_disponibles})
    
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'})

